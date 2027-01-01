"""The reads of the project's records and reports as operations (RFC-032 step 9): what `evh dataset licences`, `looks`, `picks`,
`exposure` and the rest of the older view commands answered, each now one operation with its inputs, its resource and its
structured answer; the command prints the answer as it always printed it (`say`). Nothing here writes."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator
from typing import Any

from evaluation_harness import _console
from evaluation_harness.ops import outcomes, said, shapes
from evaluation_harness.ops.refusing import refusing
from evaluation_harness.ops.registry import Op


def _num(v: Any) -> Any:
    """A score as the text views print it: four decimals, six below 0.001 (a cost per item); the JSON keeps it."""
    if isinstance(v, float):
        return f"{v:.4f}" if abs(v) >= 0.001 or v == 0 else f"{v:.6f}"
    return v


_R = "evaluation_harness.ops.records"
_STR = {"type": "string"}
#: setting-history's kinds: each the module and the entity whose saves it reads.
#: period-list's answer.
_PERIODS = {
    "type": "object",
    "required": ["model", "periods"],
    "properties": {
        "model": _STR,
        "periods": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["period", "from", "to", "commit", "dated_by", "items", "faithfulness"],
                "properties": {
                    "period": {
                        "type": "integer",
                        "description": "its number, for `evh period compare --period`",
                    },
                    "from": {"type": "string", "description": "its start (ISO)"},
                    "to": {"type": ["string", "null"], "description": "its end (ISO); null: it runs now"},
                    "commit": _STR,
                    "dated_by": {
                        "type": ["string", "null"],
                        "description": "pull: the host's pull time; commit: the commit's time, approximate (RFC-031 X2)",
                    },
                    "items": {
                        "type": ["integer", "null"],
                        "description": "the dataset's items in the period (with system and dataset)",
                    },
                    "faithfulness": shapes.record("its version's faithfulness summary", null=True),
                },
            },
        },
    },
}
#: faithfulness-show's answer: the record as written (RFC-030).
_FAITHFULNESS = {
    "type": "object",
    "required": ["model", "n", "record"],
    "properties": {
        "model": _STR,
        "n": {"type": "integer", "description": "the record's number"},
        "record": shapes.record(
            "the faithfulness record: counts, disagreements, the exceptions that name them, coverage",
            {
                "counts": {
                    "type": "object",
                    "properties": {
                        k: {"type": "integer"}
                        for k in ("items", "agree", "differ", "replay_errors", "production_missing")
                    },
                },
                "disagreements": {"type": "array", "items": shapes.record("one item that does not agree")},
                "exceptions": {"type": "array", "items": shapes.record("a named disagreement")},
                "coverage": shapes.keyed(
                    "per commit, the functions the replay entered", shapes.record("its counts")
                ),
                "actor": shapes.actor("who made it"),
            },
        ),
    },
}
#: heldout-counts' answer: counts, never an item (RFC-031 H2).
#: The integrity checks over the data tree: each check's label, whether it passed and a failure's detail, the verdict.
_CHECK = {
    "type": "object",
    "required": ["passed", "failed", "checks"],
    "properties": {
        "passed": {
            "type": "boolean",
            "description": "every check passed (the command exits 6 when one did not)",
        },
        "failed": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the labels of the checks that failed",
        },
        "checks": {
            "type": "array",
            "description": "each check as it ran: {check, ok, detail}",
            "items": {
                "type": "object",
                "properties": {
                    "check": {"type": "string"},
                    "ok": {"type": "boolean"},
                    "detail": {"type": ["string", "null"]},
                    "said": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "the indented lines the check said as it ran",
                    },
                },
            },
        },
    },
}

_COUNTS = {
    "type": "object",
    "required": ["dataset", "said", "fields", "counts"],
    "properties": {
        "dataset": _STR,
        "said": {"type": "string", "description": "what the counts are for: safety, never effect"},
        "fields": {"type": "array", "items": _STR, "description": "the allowed fields counted by"},
        "counts": {
            "type": "object",
            "description": "by group (held-out items; a capture since the boundary; project: the project's own counts), "
            "then by day (all: totals only), then n and field=value counts",
            "additionalProperties": {
                "type": "object",
                "additionalProperties": {"type": "object", "additionalProperties": {"type": "integer"}},
            },
        },
    },
}
_MUTANTS = {
    "type": "object",
    "required": ["dataset", "capture", "joined", "labelled", "mutants", "survived"],
    "properties": {
        "dataset": _STR,
        "capture": _STR,
        "joined": {"type": ["string", "null"], "description": "the outside captures joined, if any"},
        "labelled": {"type": "integer", "description": "the items the unchanged labeller labels"},
        "mutants": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["mutant", "moved"],
                "properties": {
                    "mutant": _STR,
                    "moved": {"type": "integer", "description": "the items whose class or label it moved"},
                },
            },
        },
        "survived": {
            "type": "array",
            "items": _STR,
            "description": "the mutants that moved no label: a finding",
        },
    },
}
_MEAN = {"type": ["number", "null"]}
_PERIOD_COMPARE = {
    "type": "object",
    "required": [
        "dataset",
        "period",
        "from",
        "to",
        "time_field",
        "items",
        "metric",
        "arms",
        "production",
        "as_run",
        "candidate",
        "counts",
        "disagree",
        "disagreeing",
        "paired",
        "delta",
        "p",
    ],
    "properties": {
        "dataset": _STR,
        "period": {"type": "string", "description": "the period, as named: its number and dates, or from-to"},
        "from": _STR,
        "to": {"type": ["string", "null"], "description": "its end; null: up to now"},
        "time_field": {"type": "string", "description": "the item field that dates an item"},
        "items": {"type": "integer", "description": "the dataset's items in the period"},
        "metric": _STR,
        "arms": {
            "type": "object",
            "description": "the system or run compared on each side; production null when not given",
            "properties": {"production": {"type": ["string", "null"]}, "as_run": _STR, "candidate": _STR},
        },
        "production": {**_MEAN, "description": "production's mean on the period's items"},
        "as_run": {**_MEAN, "description": "the code that ran then (the replay): its mean"},
        "candidate": {**_MEAN, "description": "the candidate's mean"},
        "counts": {
            "type": "boolean",
            "description": "the replay agrees with production there (or is faithful): it counts",
        },
        "disagree": {"type": "integer", "description": "the items where the replay and production differ"},
        "disagreeing": {"type": "array", "items": _STR, "description": "those items"},
        "paired": {"type": "integer", "description": "the items both the replay and the candidate scored"},
        "cluster": {
            "type": ["string", "null"],
            "description": "the field the p counts related items by, as the goals on the dataset name it; null: item by item",
        },
        "delta": {**_MEAN, "description": "candidate minus the code that ran, over the paired items"},
        "p": {**_MEAN, "description": "its sign-flip p"},
    },
}
_NUM = {"type": ["number", "null"]}
_RUN_COMPARE = {
    "type": "object",
    "required": [
        "dataset_id",
        "baseline",
        "candidate",
        "baseline_build",
        "candidate_build",
        "same_build",
        "dirty_build",
        "fingerprint",
        "metrics",
        "noise",
        "moved_beyond_noise",
    ],
    "properties": {
        "dataset_id": _STR,
        "baseline": _STR,
        "candidate": _STR,
        "baseline_build": _STR,
        "candidate_build": _STR,
        "same_build": {
            "type": "boolean",
            "description": "one build on both sides: a delta is the instrument or noise",
        },
        "dirty_build": {
            "type": ["boolean", "null"],
            "description": "a build was dirty; null: git could not say",
        },
        "dirt": {
            "type": "object",
            "description": "for each side whose build was dirty, which files: the ones it read, or how many it did not (RFC-044 H)",
            "additionalProperties": _STR,
        },
        "fingerprint": {
            "type": "object",
            "description": "what moved between the runs' fingerprints",
            "required": ["comparable", "match"],
            "properties": {
                "comparable": {"type": "boolean"},
                "reason": {"type": "string", "description": "why the parts cannot be compared"},
                "match": {"type": ["boolean", "null"]},
                "moved": {"type": "array", "items": _STR, "description": "the parts that moved, in order"},
                "detail": {"type": "array", "items": _STR, "description": "a line for each"},
                "confounds": {
                    "type": "array",
                    "items": _STR,
                    "description": "the moved parts that are not the arm",
                },
                "runner_differs": {"type": "boolean"},
                "runner": {
                    "type": ["string", "null"],
                    "description": "how the runners differ (outside the hash)",
                },
                "commit": {
                    "type": ["object", "null"],
                    "description": "the project's commit moved under one installed harness",
                    "properties": {"then": _STR, "now": _STR, "version": _STR},
                },
            },
        },
        "metrics": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["metric", "baseline", "candidate", "delta", "verdict"],
                "properties": {
                    "metric": _STR,
                    "baseline": _NUM,
                    "candidate": _NUM,
                    "delta": {**_NUM, "description": "null: the metric is on one side only"},
                    "verdict": _STR,
                },
            },
        },
        "noise": {**_NUM, "description": "the noise floor given"},
        "moved_beyond_noise": {"type": "integer", "description": "the metrics judged better or worse"},
    },
}
_HISTORY = {
    "goal": ("goals", "GOAL"),
    "model": ("models", "MODEL"),
    "deployment": ("models", "DEPLOYMENT"),
    "system": ("systems", "SYSTEM"),
    "scorer": ("scorers", "SCORER"),
    "fieldset": ("datasets", "FIELDSET"),
    "failure-modes": ("datasets", "FAILURE_MODES"),
}

_OBJ = {"type": "object"}
_INT = {"type": "integer"}
_NSTR = {"type": ["string", "null"]}
_LICENCES = {
    "type": "object",
    "required": ["search", "licences"],
    "properties": {
        "search": {"type": "string", "description": "the text asked for; empty when none"},
        "licences": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "allows", "url"],
                "properties": {
                    "id": {"type": "string", "description": "the SPDX id"},
                    "allows": {"type": "string", "description": "what the licence allows, in a line"},
                    "url": {"type": ["string", "null"], "description": "where its text is"},
                },
            },
        },
    },
}
_LOOKS = {
    "type": "object",
    "required": ["sets"],
    "properties": {
        "sets": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["dataset_id", "test_set", "looks", "next", "next_level", "limit"],
                "properties": {
                    "dataset_id": _STR,
                    "test_set": {"type": "boolean"},
                    "looks": {
                        "type": "array",
                        "items": shapes.record(
                            "one look spent on the test set",
                            {
                                "number": _INT,
                                "level": {"type": "number", "description": "its one-sided level"},
                                "what": _STR,
                                "at": _NSTR,
                                "actor": shapes.actor("who took it"),
                            },
                        ),
                        "description": "each look recorded, oldest first",
                    },
                    "next": {"type": "integer", "description": "the number the next look takes"},
                    "next_level": {"type": "number", "description": "the next look's one-sided level"},
                    "limit": {"type": "integer", "description": "the protective limit of looks"},
                },
            },
        }
    },
}
_PICKS = {
    "type": "object",
    "required": ["for", "picks"],
    "properties": {
        "for": {"type": "string", "description": "the target dataset asked for; empty when none"},
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["action", "from", "item", "labels"],
                "properties": {
                    "action": {"type": "string", "description": "always pick here"},
                    "from": {"type": "string", "description": "the dataset the item is picked from"},
                    "item": _STR,
                    "for": {"type": "array", "items": _STR, "description": "the datasets it is picked for"},
                    "tags": {"type": "object", "additionalProperties": _STR},
                    "note": _NSTR,
                    "capture": _NSTR,
                    "at": _STR,
                    "by": _NSTR,
                    "actor": shapes.actor("who picked it"),
                    "sha256": {
                        "type": ["string", "null"],
                        "description": "the item's source hash; null when it has none",
                    },
                    "labels": {
                        "type": "array",
                        "description": "the labels the item already has",
                        "items": {
                            "type": "object",
                            "required": ["set", "source", "label"],
                            "properties": {
                                "set": {"type": "string", "description": "<dataset>/<label set>"},
                                "source": _STR,
                                "label": _STR,
                            },
                        },
                    },
                },
            },
        },
    },
}
_COUNT_MAP = {"type": "object", "additionalProperties": _INT}
_EXPOSURE = {
    "type": "object",
    "required": ["sides"],
    "properties": {
        "sides": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["dataset_id", "items", "exposed", "reads", "by", "what"],
                "properties": {
                    "dataset_id": _STR,
                    "items": {"type": "integer", "description": "the side's items"},
                    "exposed": {"type": "integer", "description": "how many items were read"},
                    "reads": {"type": "integer", "description": "how many reads in all"},
                    "by": {**_COUNT_MAP, "description": "reads per reader"},
                    "what": {**_COUNT_MAP, "description": "reads per purpose"},
                    "rows": {
                        "type": "array",
                        "items": shapes.record(
                            "one read of the register",
                            {
                                "item_id": _STR,
                                "what": _NSTR,
                                "at": _NSTR,
                                "by": _NSTR,
                                "recorded_at": _NSTR,
                                "recorded_by": _NSTR,
                                "source": {"type": ["string", "null"], "description": "hand or harness"},
                            },
                        ),
                        "description": "each read with its item id; only with ids, for a person",
                    },
                },
            },
        }
    },
}
_SCORES_VALUE: dict[str, Any] = {"type": ["number", "null"]}
_EVIDENCE = shapes.record(
    "what the promotion rested on: the comparison with the version before, frozen",
    {
        "compared_to": {"type": ["integer", "null"], "description": "the version compared with"},
        "round": _STR,
        "measure": _NSTR,
        "not_comparable": {"type": "array", "items": _STR},
    },
)
#: What a deploy sheet says of the run's model and settings (`deploy_sheet.sheet`), for the sheet and a baseline's own.
_SHEET_PROPERTIES: dict[str, Any] = {
    "system_id": _STR,
    "run_id": {"type": ["string", "null"], "description": "the promoted run, else the latest"},
    "dataset_id": {"type": ["string", "null"]},
    "reference": {
        "type": "object",
        "description": "the reference's id and tier",
        "required": ["id", "tier"],
        "properties": {"id": {"type": ["string", "null"]}, "tier": {"type": ["string", "null"]}},
    },
    "model": {
        "type": "object",
        "description": "what the arm sent, the record and deployment, server, build, provider",
        "required": ["sent", "record", "deployment", "server", "build", "provider"],
        "properties": {
            "sent": {"type": ["string", "null"]},
            "record": {"type": ["string", "null"], "description": "the model record"},
            "deployment": shapes.record(
                "the record's deployment: id, where, tag and endpoint, those it has",
                {"id": _STR, "where": _STR, "tag": _STR, "endpoint": shapes.record("how it is called")},
                null=True,
            ),
            "server": True,
            "build": {"type": ["string", "null"], "description": "the weights' digest, revision or hash"},
            "provider": True,
        },
    },
    "sent": shapes.keyed("every setting the arm sent; the keys are the system's params", True),
    "not_sent": {"type": "array", "items": _STR, "description": "settings the arm labels but did not send"},
    "record_settings_not_sent": shapes.keyed("the model record's settings the arm did not send", True),
    "declared": {
        "type": "object",
        "description": "the settings and deployment the run declared",
        "required": ["settings", "deployment"],
        "properties": {
            "settings": shapes.keyed("each declared setting", True),
            "deployment": shapes.keyed("each declared fact of the deployment", True),
        },
    },
    "reported": {
        "type": "object",
        "description": "per key, the few values the system reported per item",
        "additionalProperties": {"type": "array", "items": _STR},
    },
    "adapter": shapes.record(
        "the adapter's id and sha256", {"id": {"type": ["string", "null"]}, "sha256": {"type": "string"}}
    ),
    "harness": {
        "type": "object",
        "description": "the harness version and commit it ran on",
        "required": ["version", "commit"],
        "properties": {
            "version": {"type": ["string", "null"]},
            "commit": {"type": ["string", "null"]},
        },
    },
}
_DIRT: dict[str, Any] = {
    "dirt_read": {
        "type": ["array", "null"],
        "items": _STR,
        "description": "a dirty run: the changed paths it read; null when that was not recorded (a run made before 0.9.0, or one the audit hook could not observe). Absent for a run that was not dirty",
    },
    "dirt_read_count": {
        "type": ["integer", "null"],
        "description": "a public server's answer for a dirty run: how many changed files it read (null: not recorded), in place of `dirt_read`",
    },
    "dirt": {"type": "string", "description": "a dirty run: which files, in a sentence"},
}
_BASELINE_VERSION: dict[str, Any] = {
    "type": "object",
    "properties": {
        "version": _INT,
        "promoted_from": {"type": "string", "description": "the run promoted"},
        "promoted_at": _STR,
        "actor": shapes.actor("who promoted it"),
        "reason": _STR,
        "replaces": {"type": "integer", "description": "the version it replaced"},
        "restores": {"description": "the version it restores, when it is a restore"},
        "evidence": _EVIDENCE,
        "dirty": {
            "type": "boolean",
            "description": "the promoted run came from a dirty tree (--allow-dirty, or it read no changed file); absent otherwise",
        },
        **_DIRT,
    },
}
_BASELINES = {
    "type": "object",
    "required": ["schema", "baselines"],
    "properties": {
        "schema": {"type": "string", "description": "the export's schema id"},
        "baselines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "goal",
                    "dataset",
                    "current",
                    "scores",
                    "repeats",
                    "reference_tier",
                    "goal_reads",
                    "reproduce",
                    "intended_use",
                    "history",
                ],
                "properties": {
                    **_BASELINE_VERSION["properties"],
                    "goal": {"type": ["string", "null"], "description": "null for a dataset's own baseline"},
                    "dataset": _STR,
                    "current": {"type": "integer", "description": "the current version's number"},
                    "scores": shapes.keyed("the scores it is read by, by metric", _SCORES_VALUE),
                    "repeats": {"type": ["integer", "null"], "description": "the repeats the scores average"},
                    "reference_tier": _NSTR,
                    "goal_reads": {
                        "type": ["string", "null"],
                        "description": "the arm the goal reads as baseline",
                    },
                    "reproduce": {
                        "type": ["object", "null"],
                        "description": "the deploy sheet of the run (only its run and system when the sheet is "
                        "of another run); null when it cannot be read",
                        "required": ["run_id", "system_id"],
                        "properties": {
                            **_SHEET_PROPERTIES,
                            "_names": {
                                "type": "array",
                                "items": _STR,
                                "description": "the names the model goes by",
                            },
                            "_adapter_spec": {"type": ["string", "null"]},
                        },
                    },
                    "intended_use": {
                        "type": ["object", "null"],
                        "description": "the goal's context and decision",
                        "required": ["context", "decision"],
                        "properties": {
                            "context": True,
                            "decision": {"type": ["string", "null"]},
                        },
                    },
                    "history": {
                        "type": "array",
                        "description": "earlier versions (every one with all_versions)",
                        "items": _BASELINE_VERSION,
                    },
                },
            },
        },
    },
}
_DEPLOY_SHEET = {
    "type": "object",
    "required": [
        "system_id",
        "run_id",
        "promoted",
        "dataset_id",
        "reference",
        "model",
        "sent",
        "not_sent",
        "record_settings_not_sent",
        "declared",
        "reported",
        "adapter",
        "harness",
    ],
    "properties": {
        **_SHEET_PROPERTIES,
        "promoted": {
            "type": ["object", "null"],
            "description": "the promotion; null for a run not promoted",
            "required": ["goal", "version", "dataset_id", "promoted_at", "reason"],
            "properties": {
                "goal": {"type": ["string", "null"]},
                "version": {"type": ["integer", "null"]},
                "dataset_id": {"type": ["string", "null"]},
                "promoted_at": {"type": ["string", "null"]},
                "reason": {"type": ["string", "null"]},
            },
        },
        "capture_check": {
            "type": "object",
            "description": "with capture: whether the capture says production ran it",
            "required": ["capture", "records", "keys", "ok"],
            "properties": {
                "capture": _STR,
                "records": _INT,
                "keys": shapes.keyed(
                    "per key the adapter reads of a record",
                    {
                        "type": "object",
                        "required": ["expected", "match", "differ", "missing"],
                        "properties": {
                            "expected": {"type": "array", "items": _STR},
                            "match": _INT,
                            "differ": shapes.keyed("how often each other value was seen", _INT),
                            "missing": _INT,
                        },
                    },
                ),
                "ok": {"type": "boolean", "description": "every key matched, none differing or missing"},
            },
        },
    },
}
_STOPPED = {
    "type": "object",
    "required": ["type", "message"],
    "properties": {
        "type": {"type": "string", "description": "the error's type"},
        "message": {
            "type": "string",
            "description": "its whole message, up to 4,000 characters, the keys the run used [key]",
        },
        "status": {"type": "integer", "description": "an HTTP error's status, from the provider's client"},
        "body": {"type": "string", "description": "an HTTP error's response body, up to 4,000 characters"},
        "chain": {
            "type": "array",
            "description": "the errors it was raised from or while handling, nearest first, each with its type and whole message (up to 4,000 characters)",
            "items": {"type": "object", "properties": {"type": _STR, "message": _STR}},
        },
    },
}
#: run-show's answer.
_RUN_SHOW = {
    "type": "object",
    "required": ["run_id", "state"],
    "properties": {
        "run_id": _STR,
        "system_id": _STR,
        "dataset_id": _STR,
        "purpose": _STR,
        "started_at": _STR,
        "state": {
            "type": "string",
            "description": "finished (it has a score), or unfinished: stopped before it finished, or still running",
        },
        "build_ref": {"type": ["string", "null"]},
        "dirty": {"type": ["boolean", "null"], "description": "whether that build had changes"},
        **_DIRT,
        "scores": {"type": "integer", "description": "how many scores the run has"},
        "stopped": {**_STOPPED, "description": "why the run stopped, when it did and said so (RFC-044 F)"},
        "failed_items": {
            "type": "array",
            "description": "the items whose call raised, each with its error (up to 4,000 characters)",
            "items": {"type": "object", "properties": {"item_id": _STR, "error": _STR}},
        },
    },
}
_RUNS = {
    "type": "object",
    "required": ["label", "labels", "count", "runs"],
    "properties": {
        "label": {"type": "string", "description": "the arm label listed"},
        "labels": {"type": "array", "items": _STR, "description": "the other labels present"},
        "left_out": {"type": "array", "items": _STR, "description": "runs left out of an arm, each with why"},
        "stopped": {
            "type": "array",
            "items": {"type": "object"},
            "description": "runs with no score (stopped before finishing, or still running): id, system, dataset, directory",
        },
        "count": {"type": "integer"},
        "runs": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "run_id",
                    "system_id",
                    "dataset_id",
                    "arm",
                    "created_at",
                    "build_ref",
                    "dirty",
                    "directory",
                    "scores",
                ],
                "properties": {
                    "run_id": _STR,
                    "system_id": _NSTR,
                    "dataset_id": _STR,
                    "arm": _STR,
                    "created_at": _NSTR,
                    "build_ref": {"type": ["string", "null"], "description": "the harness build it ran on"},
                    "dirty": {"type": ["boolean", "null"], "description": "whether that build had changes"},
                    **_DIRT,
                    "directory": _STR,
                    "scores": shapes.keyed("its scores by metric", _SCORES_VALUE),
                    "coverage": shapes.keyed(
                        "per metric held on some items only: how many of how many",
                        {
                            "type": "object",
                            "required": ["items", "of"],
                            "properties": {"items": _INT, "of": _INT},
                        },
                    ),
                    "joined": {
                        "type": "object",
                        "description": "a repeat read with the run it repeats, on a different harness build",
                        "required": ["of", "differs"],
                        "properties": {"of": _STR, "differs": {"type": "array", "items": _STR}},
                    },
                },
            },
        },
    },
}
_FOLDER_COUNT = {
    "type": "object",
    "required": ["folder", "kind", "files"],
    "properties": {"folder": _STR, "kind": _STR, "files": _INT},
}
_DATA_LIST = {
    "type": "object",
    "description": "one of overview, listing or search, by what was asked",
    "properties": {
        "overview": {
            "type": "object",
            "required": ["store", "database", "database_bytes", "settings", "data"],
            "properties": {
                "store": {"type": "string", "description": "files or sqlite"},
                "database": _NSTR,
                "database_bytes": {"type": ["integer", "null"]},
                "settings": {"type": "array", "items": _FOLDER_COUNT},
                "data": {"type": "array", "items": _FOLDER_COUNT},
            },
        },
        "listing": {
            "type": "object",
            "required": ["path", "settings_folder", "kind", "also_new", "total", "offset", "entries"],
            "properties": {
                "path": _STR,
                "settings_folder": _NSTR,
                "kind": {"type": ["string", "null"], "description": "what a settings folder holds"},
                "also_new": {"type": ["string", "null"], "description": "a file the folder can make"},
                "total": {"type": "integer", "description": "the entries in the folder"},
                "offset": _INT,
                "entries": {
                    "type": "array",
                    "description": "one page: folders and runs first, then files",
                    "items": {
                        "type": "object",
                        "required": ["name", "path", "type"],
                        "properties": {
                            "name": _STR,
                            "path": _STR,
                            "type": {"type": "string", "description": "folder, run or file"},
                            "files": {"type": "integer", "description": "a folder's file count"},
                            "dataset": {"type": ["string", "null"], "description": "a run's dataset"},
                            "items": {"type": ["integer", "null"], "description": "a run's item count"},
                            "made": _NSTR,
                            "finished": {"type": "boolean", "description": "a run: whether it has scores"},
                            "kind": {"type": "string", "description": "a file's kind"},
                            "size": {"type": "integer", "description": "a file's bytes"},
                            "modified": _NSTR,
                        },
                    },
                },
            },
        },
        "search": {
            "type": "object",
            "required": ["query", "total", "paths"],
            "properties": {
                "query": _STR,
                "total": {"type": "integer", "description": "the files that match"},
                "paths": {"type": "array", "items": _STR, "description": "the first of them"},
            },
        },
        "find": {"type": "string", "description": "the text searched for; with search"},
    },
}
_DATA_FILE = {
    "type": "object",
    "required": ["path", "kind", "size", "modified", "sha256", "text", "editable"],
    "properties": {
        "path": _STR,
        "kind": {"type": "string", "description": "what the file is: setting, run-file, code ..."},
        "size": {"type": "integer", "description": "bytes"},
        "modified": _NSTR,
        "sha256": _STR,
        "text": {"type": ["string", "null"], "description": "null when the file is binary"},
        "editable": {"type": "boolean", "description": "whether it is a setting"},
        "written_by": {"type": "string", "description": "the command that writes it; not on a setting"},
        "run": {"type": "string", "description": "the run folder, on a run's file"},
        "setting_kind": {"type": "string", "description": "what the setting is, on a setting"},
        "runs_made": {"type": "integer", "description": "the runs made with a system, on a system's file"},
    },
}
_DATA_SHOW = {
    "type": "object",
    "required": ["file"],
    "properties": {
        "file": _DATA_FILE,
        "values": shapes.keyed("a setting's fields; with fields", True),
        "text_only": {"type": "boolean", "description": "whether text was asked for; without fields"},
    },
}
_SAVE = {
    "type": "object",
    "required": ["at", "by", "was"],
    "properties": {
        "at": _STR,
        "by": {"type": "string", "description": "who saved it"},
        "was": shapes.record("the setting before the save; null when it was made then", null=True),
    },
}
_SETTING_HISTORY = {
    "type": "object",
    "required": ["kind", "id", "saves"],
    "properties": {
        "kind": _STR,
        "id": _STR,
        "saves": {"type": "array", "items": _SAVE, "description": "newest first"},
    },
}
_DATASET_CARD = {
    "type": "object",
    "required": ["dataset_id", "format", "card", "missing"],
    "properties": {
        "dataset_id": _STR,
        "format": {"type": "string", "enum": ["text", "croissant", "hf-readme"]},
        "card": {
            "type": ["string", "object"],
            "description": "text or a Hugging Face README as a string; Croissant as a JSON document",
            "additionalProperties": True,
        },
        "missing": {
            "type": "array",
            "items": _STR,
            "description": "Croissant's required fields the record lacks",
        },
    },
}
_WORDS = shapes.record(
    "min, quartiles, max and a histogram of [low, high, count]; empty for no items",
    {
        "min": _INT,
        "p25": _INT,
        "median": _INT,
        "p75": _INT,
        "max": _INT,
        "histogram": {"type": "array", "items": {"type": "array", "items": _INT}},
    },
)
_DATASET_ITEMS = {
    "type": "object",
    "required": ["dataset_id", "items_sha256", "made_at", "harness", "items", "references", "rows"],
    "properties": {
        "dataset_id": _STR,
        "items_sha256": _STR,
        "made_at": _STR,
        "harness": {"type": "string", "description": "the harness version that wrote the profile"},
        "source": {
            "type": ["object", "array", "string", "null"],
            "description": "where the items came from, as the dataset's record states it",
            "additionalProperties": True,
        },
        "items": shapes.record(
            "the item count, kind (text, json, pictures or bytes) and word statistics (size statistics for bytes)",
            {"n": _INT, "kind": _STR, "words": _WORDS, "bytes": _WORDS},
        ),
        "references": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "shape"],
                "properties": {
                    "id": {"type": "string"},
                    "items": {"type": "integer", "description": "absent when its texts were not read"},
                    "shape": {"type": "string", "description": "lists, record, labels, text or absent"},
                    "words": _WORDS,
                    "entries": {**_WORDS, "description": "for lists: statistics of their lengths"},
                    "keys": {"type": "array", "items": _STR, "description": "for records: their fields"},
                    "labels": shapes.keyed("for labels: how many items have each", _INT),
                    "note": {"type": "string", "description": "why it is absent"},
                },
            },
            "description": "each reference's id and shape",
        },
        "rows": {
            "type": "array",
            "description": "one per item (only the one asked for, with its text when here, given item)",
            "items": {
                "type": "object",
                "required": ["item_id", "words", "reference"],
                "properties": {
                    "item_id": _STR,
                    "words": {"type": ["integer", "null"], "description": "null for an item that is bytes"},
                    "bytes": {
                        "type": "integer",
                        "description": "a byte item's size (RFC-044 B): present for a dataset whose items are bytes",
                    },
                    "media_type": {
                        "type": ["string", "null"],
                        "description": "a byte item's media type, from its suffix",
                    },
                    "sha256": {
                        "type": ["string", "null"],
                        "description": "a byte item's hash; left out of a hidden dataset's public answer",
                    },
                    "reference": shapes.keyed("per reference id, how it reads", _STR),
                    "source_url": _STR,
                    "text": {"type": "string", "description": "the item's text, when it is here"},
                },
            },
        },
        "text_hidden": {"type": "boolean", "description": "a public answer for a hidden dataset: no text"},
        "item": {"type": "string", "description": "the item asked for"},
    },
}
_SEARCH = {
    "type": "object",
    "required": ["words", "hits"],
    "properties": {
        "words": {"type": "array", "items": _STR, "description": "the words searched, lowercased"},
        "hits": {
            "type": "array",
            "description": "the best 40, as the page ranks them",
            "items": {
                "type": "object",
                "required": ["k", "t", "d"],
                "properties": {
                    "k": {
                        "type": "string",
                        "description": "what it is: dataset, arm, reference, metric or goal",
                    },
                    "t": {"type": "string", "description": "its title"},
                    "d": {"type": "string", "description": "its description"},
                    "id": {"type": "string", "description": "its id, for an arm or a goal"},
                },
            },
        },
    },
}

OPS = (
    Op("dataset-licences", "read", "the licences a dataset can name (SPDX ids), a line each: pick one for `--licence`",
       "GET", "/licences", f"{_R}:licences", f"{_R}:say_licences", output=_LICENCES,
       inputs={"search": {"type": "string", "description": "keep the licences whose id or line contains this (any case)"}}),
    Op("heldout-looks", "read", "the looks each test set allows: its looks so far, the next one's level and its limit",
       "GET", "/looks", f"{_R}:looks", f"{_R}:say_looks", output=_LOOKS,
       inputs={"dataset": {"type": "string", "description": "one test set (default: every one)"}}),
    Op("dataset-picks", "read", "the picks waiting for the next version of governed datasets: per target, where each came from, its labels, tags and note",
       "GET", "/picks", f"{_R}:picks", f"{_R}:say_picks", output=_PICKS,
       inputs={
           "for": {"type": "string", "description": "only the picks for this dataset"},
           "tag": {"type": "array", "items": _STR, "description": "KEY=VALUE: only picks with this tag"},
       }),
    Op("heldout-list", "read", "a held-out side's exposure register, in counts: who read how many of its items, and what for",
       "GET", "/exposure", f"{_R}:exposure", f"{_R}:say_exposure", output=_EXPOSURE,
       inputs={
           "dataset": {"type": "string", "description": "the held-out side (default: every one)"},
           "ids": {"type": "boolean", "description": "each read with its item id (a person only)"},
       },
       tool_hidden=("ids",), public_dropped="a held-out side's reads are the project's own"),
    Op("heldout-counts", "read", "counts over a held-out side by the fields it was sealed with: for safety, never to judge effect (RFC-031)",
       "GET", "/datasets/{dataset}/sealed-counts", f"{_R}:sealed_counts", f"{_R}:say_sealed_counts", output=_COUNTS,
       inputs={
           "by": {"type": "string", "description": "the allowed fields to group by, comma-separated (default: every allowed one)"},
           "capture": {"type": "string", "description": "also count this capture's records on the held-out side of the boundary"},
           "no_day": {"type": "boolean", "description": "totals only, not per day"},
       }, public_dropped="a held-out side's counts are for the project's own safety watch"),
    Op("period-list", "read", "a code record's deployed periods, numbered, dated, with their faithfulness (RFC-031)",
       "GET", "/models/{model}/periods", f"{_R}:periods", f"{_R}:say_periods", output=_PERIODS, inputs={
           "system": {"type": "string", "description": "a replay system: count the dataset's items per period by its time field"},
           "dataset": {"type": "string", "description": "the dataset whose items are counted (with system)"},
       }),
    Op("period-compare", "read", "a past period at its own code, beside a candidate on the same items: production, the as-run replay and the candidate, with the paired test (RFC-031)",
       "GET", "/systems/{system}/period-compare", f"{_R}:period_compare", f"{_R}:say_period_compare", output=_PERIOD_COMPARE,
       inputs={
           "dataset": {"type": "string", "description": "the dataset the three runs are on"},
           "candidate": {"type": "string", "description": "the candidate: a run id, or a system id (its latest run on the dataset)"},
           "production": {"type": "string", "description": "production's recorded arm (arm-from-capture): a run id, as faithfulness takes, or a system id"},
           "period": {"type": "integer", "description": "the code record's deployed period, by number (evh period list)"},
           "from": {"type": "string", "description": "the period's start (ISO, with an offset)"},
           "to": {"type": "string", "description": "its end (default: now)"},
           "metric": {"type": "string", "description": "the measure (default: the metric that decides on the dataset: its goal's measure, else the replay run's primary metric)"},
       }, required=("dataset", "candidate")),
    Op("faithfulness-show", "read", "a faithfulness record of a code record: its counts, every disagreement and who named which, and its coverage (RFC-030)",
       "GET", "/models/{model}/faithfulness", f"{_R}:faithfulness_show", f"{_R}:say_faithfulness_show",
       output=_FAITHFULNESS,
       inputs={"n": {"type": "integer", "description": "the faithfulness record's number (default: the newest)"}}),
    Op("label-mutants", "read", "mutation-test a labeller: each named change to the rules or the join must move some labels (RFC-031)",
       "GET", "/datasets/{dataset}/label-mutants", f"{_R}:label_mutants", f"{_R}:say_label_mutants", output=_MUTANTS,
       inputs={
           "capture": {"type": "string", "description": "the capture whose records hold the decisions"},
           "map": {"type": "string", "description": "the rules"},
           "outcomes": outcomes.OUTCOMES,
           "mutants": {"type": "string", "description": "a project's own mutants (FILE.py: mutants(rules), join_mutants(join))"},
       }, required=("capture", "map"), tool_hidden=("mutants",), status=f"{_R}:label_mutants_status",
       public_dropped="it reads a rules file by path and the captures, which are this machine's"),
    Op("check", "read", "schema and integrity checks over the data tree: each check exists because its absence let a real defect through; run it before you trust any number",
       "GET", "/validate", f"{_R}:validate", f"{_R}:say_validate", output=_CHECK, printer=f"{_R}:print_validate",
       status=f"{_R}:validate_status", public_dropped="a public copy is not a whole project: validate fails by design"),
    Op("run-compare", "read", "diff two runs, fingerprint first; refused when the comparison would be meaningless: another dataset, or other items (an --items subset against the whole)",
       "GET", "/run-compare", f"{_R}:run_compare", f"{_R}:say_run_compare", output=_RUN_COMPARE,
       inputs={
           "baseline": {"type": "string", "description": "the baseline run's id"},
           "candidate": {"type": "string", "description": "the candidate run's id"},
           "noise": {"type": "number", "description": "the arm's own spread; deltas at or below it are reported as noise (0 means the arm is deterministic)"},
       }, required=("baseline", "candidate")),
    Op("baseline-list", "read", "the baselines: each goal's on each dataset, and each dataset's own, with their evidence and history (RFC-027); the export a production system reads",
       "GET", "/baselines", f"{_R}:baselines", f"{_R}:say_baselines", output=_BASELINES, status="",
       inputs={
           "goal": {"type": "string", "description": "only this goal's baselines"},
           "no_goal": {"type": "boolean", "description": "only the datasets' own baselines (runs with no goal)"},
           "dataset": {"type": "string", "description": "only this dataset's"},
           "all_versions": {"type": "boolean", "description": "every version in the history, the current included"},
       }),
    Op("system-deploy-sheet", "read", "what production must match to run what was measured (RFC-023): the model, its record and deployment, every setting the arm sent, what it reported per item; and whether a capture says production ran it",
       "GET", "/systems/{system}/deploy-sheet", f"{_R}:deploy_sheet", f"{_R}:say_deploy_sheet", output=_DEPLOY_SHEET, status=f"{_R}:deploy_sheet_status",
       inputs={"capture": {"type": "string", "description": "a capture whose records say what production ran (the adapter's production_ran)"}}),
    Op("run-list", "read", "the runs, each with the three things that make a number mean something: its id, its build and its scores (the baselines: evh baseline list)",
       "GET", "/runs", f"{_R}:runs_list", f"{_R}:say_runs_list", output=_RUNS,
       inputs={"label": {"type": "string", "description": 'the arm label to list (default: "", the plain runs; the labels present are named in the answer)'}}),
    Op("run-show", "read", "one run: what it ran, whether it finished, and for a run that stopped the whole error it stopped with (its type, message, and an HTTP error's status and body), and each failed item's error",
       "GET", "/runs/{run}", f"{_R}:run_show", f"{_R}:say_run_show", output=_RUN_SHOW,
       public_dropped="a run's error may quote the item it was sent, and the record is the project's own"),
    Op("data-list", "read", "what the project keeps under data/, in either store: the overview, one folder, or the files a name matches (UXS-004)",
       "GET", "/data", f"{_R}:data_ls", f"{_R}:say_data_ls", output=_DATA_LIST,
       inputs={
           "path": {"type": "string", "description": "a folder under data/ (default: the overview)"},
           "find": {"type": "string", "description": "every file whose path holds TEXT"},
           "offset": {"type": "integer", "description": "the first entry of a long folder to list"},
       }, positional=("path",), public_dropped="the project's files are this machine's (the data page, UXS-004)"),
    Op("data-show", "read", "one file the project keeps under data/, in either store: its text, size, date and sha256, or a setting's fields (UXS-004)",
       "GET", "/data/file", f"{_R}:data_show", f"{_R}:say_data_show", output=_DATA_SHOW,
       inputs={
           "path": {"type": "string", "description": "the file, relative to data/"},
           "text": {"type": "boolean", "description": "its text only, nothing else"},
           "fields": {"type": "boolean", "description": "a setting's fields, one KEY: value a line"},
       }, required=("path",), positional=("path",), public_dropped="a file's text is this machine's: a hidden dataset's items too (the data page, UXS-004)"),
    Op("history", "read", "a setting's saves, newest first: when, by whom, what it was (a goal, model, deployment, system, scorer, fieldset or failure-mode list)",
       "GET", "/history", f"{_R}:setting_history", f"{_R}:say_setting_history", output=_SETTING_HISTORY,
       inputs={
           "kind": {"type": "string", "enum": list(_HISTORY), "description": "what the setting is"},
           "id": {"type": "string", "description": "its id (a deployment's: MODEL/DEPLOYMENT)"},
       }, required=("kind", "id"), positional=("kind", "id")),
    Op("dataset-card", "read", "a dataset's card: what it is, where it came from and the datasheet's answers; or the same as Croissant 1.1 or a Hugging Face README",
       "GET", "/datasets/{dataset}/card", f"{_R}:dataset_card", f"{_R}:say_dataset_card", output=_DATASET_CARD, printer=f"{_R}:print_dataset_card",
       inputs={
           "format": {"type": "string", "enum": ["text", "croissant", "hf-readme"], "description": "how the card is written (default text)"},
           "creator": {"type": "string", "description": "with format croissant: who made the dataset (a record has no creator)"},
       }),
    Op("dataset-items", "read", "what is inside a dataset, without its text: its shape, then one row per item, or one item and its text when it is here (`evh dataset profile` writes the profile)",
       "GET", "/datasets/{dataset}/items", f"{_R}:dataset_items", f"{_R}:say_dataset_items", output=_DATASET_ITEMS,
       inputs={"item": {"type": "string", "description": "one item: its id, or the start of it; its text when it is here"}},
       public_hidden=("item",)),
    Op("search", "read", "the catalog's search: datasets, arms, reference sets, metrics and goals, with the command that shows each hit",
       "GET", "/search", f"{_R}:search", f"{_R}:say_search", output=_SEARCH, status=f"{_R}:search_status",
       inputs={"text": {"type": "array", "items": _STR, "minItems": 1, "description": "the words to look for"}},
       required=("text",), positional=("text",)),
)  # fmt: skip


def sealed_counts(
    dataset: str, by: str | None = None, capture: str | None = None, no_day: bool = False
) -> dict[str, Any]:
    """heldout-counts' answer."""
    from evaluation_harness import sealed_counts as sc  # noqa: PLC0415

    with refusing():
        return sc.counts(dataset, by, capture, no_day)


def say_sealed_counts(r: dict[str, Any]) -> str:
    """heldout-counts' answer as text."""
    from evaluation_harness import sealed_counts as sc  # noqa: PLC0415

    return sc.say(r)


def periods(model: str, system: str | None = None, dataset: str | None = None) -> dict[str, Any]:
    """period-list's answer (`view_periods`)."""
    from evaluation_harness import view_periods  # noqa: PLC0415

    with refusing():
        return view_periods.periods(model, system, dataset)


def say_periods(r: dict[str, Any]) -> str:
    """period-list's answer as text."""
    from evaluation_harness import view_periods  # noqa: PLC0415

    return view_periods.say(r)


def period_compare(system: str, dataset: str, candidate: str, **given: Any) -> dict[str, Any]:
    """period-compare's answer (`period_compare`)."""
    from evaluation_harness import period_compare as pc  # noqa: PLC0415

    with refusing():
        return pc.compare(system, dataset, candidate, **given)


def say_period_compare(r: dict[str, Any]) -> str:
    """period-compare's answer as text."""
    from evaluation_harness import period_compare as pc  # noqa: PLC0415

    return pc.say(r)


def faithfulness_show(model: str, n: int | None = None) -> dict[str, Any]:
    """faithfulness-show's answer."""
    from evaluation_harness import faithfulness_show as fs  # noqa: PLC0415

    with refusing():
        return fs.show(model, n)


def say_faithfulness_show(r: dict[str, Any]) -> str:
    """faithfulness-show's answer as text."""
    from evaluation_harness import faithfulness_show as fs  # noqa: PLC0415

    return fs.say(r)


def label_mutants(
    dataset: str,
    capture: str,
    map: str,
    mutants: str | None = None,
    outcomes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """label-mutants' answer (`label_mutants`)."""
    from evaluation_harness import label_mutants as lm  # noqa: PLC0415

    with refusing():
        return lm.mutate(dataset, capture, map, mutants, outcomes)


def say_label_mutants(r: dict[str, Any]) -> str:
    """label-mutants' answer as text."""
    from evaluation_harness import label_mutants as lm  # noqa: PLC0415

    return lm.say(r)


def say_validate(r: dict[str, Any]) -> str:
    """check's answer as lines: each check, and the verdict (the command prints the checks as they run)."""
    out = [
        f"  {'ok  ' if c['ok'] else 'FAIL'} {c['check']}" + (f" — {c['detail']}" if c.get("detail") else "")
        for c in r["checks"]
    ]
    return "\n".join(
        [*out, "VALIDATION PASSED" if r["passed"] else f"VALIDATION FAILED — {len(r['failed'])} check(s)"]
    )


def label_mutants_status(r: dict[str, Any]) -> int:
    """6 when a mutant survived: the labeller does not feel that change."""
    return 6 if r.get("survived") else 0


def validate_status(r: dict[str, Any]) -> int:
    """1 when a check failed."""
    from evaluation_harness._common import EXIT_PROBLEMS  # noqa: PLC0415

    return 0 if r.get("passed") else EXIT_PROBLEMS


validate, print_validate = said.of("evaluation_harness.validate_tree", status=validate_status)


def run_compare(baseline: str, candidate: str, noise: float | None = None) -> dict[str, Any]:
    """run-compare's answer (`compare_runs`)."""
    from evaluation_harness import compare_runs  # noqa: PLC0415

    with refusing():
        return compare_runs.compare(baseline, candidate, noise)


def say_run_compare(r: dict[str, Any]) -> str:
    """run-compare's answer as text."""
    from evaluation_harness import compare_runs  # noqa: PLC0415

    return compare_runs.say(r)


def licences(search: str | None = None) -> dict[str, Any]:
    """The licences whose id or line contains `search`, each with where its text is."""
    from evaluation_harness._licences import LICENCES, url  # noqa: PLC0415

    q = (search or "").lower()
    return {
        "search": search or "",
        "licences": [
            {"id": i, "allows": line, "url": url(i)}
            for i, line in LICENCES
            if q in i.lower() or q in line.lower()
        ],
    }


def say_licences(r: dict[str, Any]) -> str:
    """licences' answer as text: a line each, then the two that are not in the list."""
    from evaluation_harness._licences import UNKNOWN  # noqa: PLC0415

    rows = r["licences"]
    if not rows:
        return (
            f"No licence matches {r['search']!r}. `{UNKNOWN}` when the source states none; "
            "LicenseRef-<name> for your own."
        )
    width = max(len(x["id"]) for x in rows)
    out = [f"{x['id']:<{width}}  {x['allows']}" for x in rows]
    out += [
        "",
        f"{UNKNOWN:<{width}}  the source states no licence",
        f"{'LicenseRef-<name>':<{width}}  a licence of its own, described in the dataset's card",
        "",
        "Set it: evh dataset create D … --licence ID, or on a dataset: evh dataset set --licence ID",
    ]
    return "\n".join(out)


def looks(dataset: str | None = None) -> dict[str, Any]:
    """Every test set's looks (or the one named): its look counts, next level and limit."""
    from evaluation_harness import _looks, _store  # noqa: PLC0415
    from evaluation_harness._common import _paths  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    if dataset and not _looks.is_test_set(dataset):
        raise Problem(
            f"{dataset} is not a test set (a goal's role: test, or a sealed side of a split)", "not-found"
        )
    d = _paths()["DATASETS"]
    ids = sorted(p.stem for p in _store.glob(d, "*.json")) if _store.is_dir(d) else []
    sets = [dataset] if dataset else [i for i in ids if _looks.is_test_set(i)]
    return {"sets": [_looks.summary(ds) for ds in sets]}


def say_looks(r: dict[str, Any]) -> str:
    """looks' answer as text: a line a test set, a line a look."""
    from evaluation_harness._actor import said as _said  # noqa: PLC0415

    out = []
    for s in r["sets"]:
        out.append(
            f"{s['dataset_id']}: {len({x.get('key') for x in s['looks']})} look(s) of {s['limit']}; the next is look "
            f"{s['next']}, one-sided at {s['next_level']:.4%}"
        )
        # One question is one look (_looks module doc): a decision may write several records of it, as study-confirm
        # does (the look named before its runs, the verdict after), so a look is one row.
        by_key: dict[Any, list[dict[str, Any]]] = {}
        for x in s["looks"]:
            by_key.setdefault(x.get("key"), []).append(x)
        for recs in by_key.values():
            x = recs[0]
            out.append(
                f"  look {x.get('number')}  {x.get('level'):.4%}  {x.get('what')}  by "
                f"{_said(x.get('actor'))}  {x.get('at') or ''}"
                + (f"  {x['verdict']}" if x.get("verdict") else "")
                + (
                    f"  ({len(recs)} records of this look, the last {recs[-1].get('at') or ''})"
                    if len(recs) > 1
                    else ""
                )
            )
    if not r["sets"]:
        out.append(
            "no test sets: a goal's dataset with role: test, or a split's sealed side (dataset-split --seal)"
        )
    return "\n".join(out)


def picks(**inputs: Any) -> dict[str, Any]:
    """The picks waiting (for one dataset, or with every tag given), each with the labels its item already has."""
    from evaluation_harness._label_sets import label_line, labels_for, source_line  # noqa: PLC0415
    from evaluation_harness._picks import waiting  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    tags = {}
    for t in inputs.get("tag") or []:
        k, sep, v = t.partition("=")
        if not sep:
            raise Problem(f"tag {t!r}: KEY=VALUE", "bad-argument")
        tags[k] = v
    target = inputs.get("for")
    rows = waiting(target, tags or None)
    labels_by_ds: dict = {}
    for r in rows:
        ds = r["from"]
        if ds not in labels_by_ds:
            labels_by_ds[ds] = labels_for(ds)
        r["labels"] = [
            {
                "set": f"{x['dataset_id']}/{x['set']}",
                "source": source_line(x["source"]),
                "label": label_line(x["text"]),
            }
            for x in labels_by_ds[ds].get(r["item"], [])
        ]
    return {"for": target or "", "picks": rows}


def say_picks(r: dict[str, Any]) -> str:
    """picks' answer as text: per target, a line a pick."""
    rows = r["picks"]
    if not rows:
        return "No picks waiting (evh dataset pick D --item X --for V)."
    groups: dict[str, list] = {}
    for p in rows:
        for t in p.get("for") or [""]:
            if not r["for"] or t == r["for"]:
                groups.setdefault(t, []).append(p)
    out = []
    for t in sorted(groups, key=lambda x: (x == "", x)):
        out.append(f"{t or 'no target yet'}: {len(groups[t])} pick(s) waiting")
        for p in groups[t]:
            labels = "; ".join(f"{x['source']}: {x['label']}" for x in p["labels"]) or "none yet"
            tag = " ".join(f"{k}={v}" for k, v in sorted((p.get("tags") or {}).items()))
            out.append(
                f"  {p['item']}  from {p['from']}"
                + (f" (capture {p['capture']})" if p.get("capture") else "")
                + f"  labels: {labels}"
                + (f"  [{tag}]" if tag else "")
                + (f'  "{p["note"]}"' if p.get("note") else "")
            )
    return "\n".join(out)


def exposure(dataset: str | None = None, ids: bool = False) -> dict[str, Any]:
    """The held-out sides' registers in counts (the one named, or every one); `ids` adds each read, for a person."""
    from collections import Counter  # noqa: PLC0415

    from evaluation_harness import _exposure, _store  # noqa: PLC0415
    from evaluation_harness._common import DATA, load_dataset  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    if ids:
        from evaluation_harness._actor import actor  # noqa: PLC0415

        if actor()["type"] != "person":
            raise Problem(
                "ids prints a held-out side's item ids: a person's command (an agent reads the counts)",
                "not-allowed",
            )
        if not dataset:
            raise Problem("ids needs a dataset", "bad-argument")
    if dataset and not _exposure.applies(dataset):
        raise Problem(
            f"{dataset} is not a held-out side (no seal): it has no exposure register", "not-allowed"
        )
    if dataset:
        names = [dataset]
    else:
        root = DATA / "datasets"
        names = [
            i
            for i in (sorted(p.stem for p in _store.glob(root, "*.json")) if _store.is_dir(root) else [])
            if _exposure.applies(i)
        ]
    sides = []
    for ds in names:
        rows = _exposure.rows(ds)
        n_items = len(load_dataset(ds)["items"])
        read = {str(x.get("item_id")) for x in rows}
        sides.append(
            {
                "dataset_id": ds,
                "items": n_items,
                "exposed": len(read),
                "reads": len(rows),
                "by": dict(Counter(str(x.get("by")) for x in rows)),
                "what": dict(Counter(str(x.get("what")) for x in rows)),
                **({"rows": rows} if ids else {}),
            }
        )
    return {"sides": sides}


def say_exposure(r: dict[str, Any]) -> str:
    """exposure's answer as text: per side, how many items were read, by whom and what for."""
    if not r["sides"]:
        return "No held-out sides (dataset-split --seal makes one)."
    out = []
    for s in r["sides"]:
        out.append(
            f"{s['dataset_id']}: {s['exposed']} of {s['items']} item(s) exposed ({s['items'] - s['exposed']} unread), "
            f"{s['reads']} read(s)"
        )
        out += [f"  by {k}: {n}" for k, n in sorted(s["by"].items(), key=lambda kv: -kv[1])]
        out += [f"  what: {k}: {n}" for k, n in sorted(s["what"].items(), key=lambda kv: -kv[1])]
        out += [
            f"  {x.get('item_id')}  {x.get('at')}  {x.get('by')}  {x.get('what')}  ({x.get('source')})"
            for x in s.get("rows", [])
        ]
    return "\n".join(out)


def baselines(**inputs: Any) -> dict[str, Any]:
    """Every selected baseline with its current version, how to reproduce it and its history."""
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.view_baselines import SCHEMA, lines  # noqa: PLC0415

    goal, no_goal = inputs.get("goal"), bool(inputs.get("no_goal"))
    if goal and no_goal:
        raise Problem("goal and no_goal: one or the other", "bad-argument")
    with refusing():
        rows = lines(goal, no_goal, inputs.get("dataset"), bool(inputs.get("all_versions")))
    return {"schema": SCHEMA, "baselines": rows}


def say_baselines(r: dict[str, Any]) -> str:
    """baselines' answer as text: per baseline, its run, why, scores, evidence and history."""
    from evaluation_harness._common import how  # noqa: PLC0415

    rows = r["baselines"]
    if not rows:
        return "no baselines yet: promote a run:  " + how(
            'evh run promote <id> --reason "..."', 'make run-promote RUN=<id> REASON="..."'
        )
    out = []
    for b in rows:
        from evaluation_harness._actor import said  # noqa: PLC0415

        named = said(b.get("actor"))
        out.append(f"{b['goal'] or 'the dataset'}'s baseline on {b['dataset']}: version {b['current']}")
        out.append(
            f"    run      {b.get('promoted_from')}, promoted {str(b.get('promoted_at') or '')[:10]} by {named}"
            + (f"  [{b['dirt']}]" if b.get("dirt") else "")
        )
        if b.get("goal_reads"):
            out.append(
                f"    the goal reads {b['goal_reads']} as its baseline (the promoted arm, or its re-score)"
            )
        out.append(f"    why      {b.get('reason', '(none recorded)')}")
        label = f"scores (mean of {b['repeats']} repeats)" if b.get("repeats") else "scores"
        out.append(
            f"    {label}   " + "  ".join(f"{k}={_num(v)}" for k, v in (b.get("scores") or {}).items())
        )
        ev = b.get("evidence") or {}
        vd = ev.get("verdict")
        if ev.get("compared_to") is None:
            out.append("    evidence the first version: nothing to compare with")
        elif vd:
            out.append(
                f"    evidence against version {ev['compared_to']}: {vd.get('outcome')}, delta {vd.get('delta'):+.4f},"
                f" p {vd.get('p'):.4g} on {ev.get('measure')} (n={ev.get('n')})"
            )
        else:
            out.append(
                f"    evidence against version {ev['compared_to']}: no test ({'; '.join(ev.get('not_comparable') or [])})"
            )
        for h in b["history"]:
            what = (
                f"restores {h['restores']}"
                if h.get("restores")
                else (f"replaced {h['replaces']}" if h.get("replaces") else "first")
            )
            out.append(
                f"    v{h['version']:<4}   {str(h.get('promoted_at') or '')[:10]} {h.get('promoted_from')} ({what}): {h.get('reason', '')}"
                + (f"  [{h['dirt']}]" if h.get("dirt") else "")
            )
    return "\n".join(out)


def deploy_sheet(system: str, capture: str | None = None) -> dict[str, Any]:
    """The deploy sheet of a system's promoted run (else its latest), and with `capture` whether the capture says
    production ran it."""
    from evaluation_harness import deploy_sheet as ds  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    with refusing():
        s = ds.sheet(system)
        c = ds.check(s, capture) if capture else None
    out = {k: v for k, v in s.items() if not k.startswith("_")}
    if c is not None:
        ok = bool(c["keys"]) and all(not k["differ"] and not k["missing"] for k in c["keys"].values())
        out["capture_check"] = {**c, "ok": ok}
    return _plain(out)


def deploy_sheet_status(r: dict[str, Any]) -> int:
    """1 when a capture was checked and production did not run the promoted model and prompt on every decision."""
    from evaluation_harness._common import EXIT_PROBLEMS  # noqa: PLC0415

    return EXIT_PROBLEMS if r.get("capture_check") and not r["capture_check"]["ok"] else 0


def _say_capture(c: dict[str, Any], out: list[str]) -> None:
    """deploy-sheet's lines on a capture checked against the promoted model and prompt."""
    out.append(f"\ncapture {c['capture']}: {c['records']} record(s)")
    for k, row in c["keys"].items():
        if row["missing"] == c["records"] and not row["match"] and not row["differ"]:
            out.append(f"  {k:<12} production recorded none, so it cannot be checked")
            continue
        line = f"  {k:<12} {row['match']} match"
        if row["differ"]:
            line += "; differ: " + ", ".join(
                f"{v} ({n})" for v, n in sorted(row["differ"].items(), key=lambda kv: -kv[1])[:5]
            )
        if row["missing"]:
            line += f"; not recorded: {row['missing']}"
        out.append(line + f"   (expected: {', '.join(row['expected']) or 'nothing the run reported'})")
    if not c["keys"]:
        out.append("  the adapter's production_ran said nothing for any record")
    out.append(
        "\nevery captured decision was made by the promoted model and prompt"
        if c["ok"]
        else "\nNOT every captured decision was made by the promoted model and prompt (above: what differs)"
    )


def say_deploy_sheet(s: dict[str, Any]) -> str:
    """deploy-sheet's answer as text."""
    out: list[str] = []
    p = s["promoted"]
    out.append(f"deploy sheet: {s['system_id']}")
    ref = s.get("reference") or {}
    against = f"{ref['id']} ({ref.get('tier') or 'no tier'})" if ref.get("id") else "no reference"
    out.append(f"  measured by   {s['run_id']} on {s['dataset_id']}, against {against}")
    out.append(
        f"  promoted      as {p['goal'] or 'the dataset'}'s baseline on {p['dataset_id']}, version {p['version']},"
        f" {p['promoted_at']}"
        if p
        else "  promoted      no: this is the arm's latest run, not a baseline"
    )
    mm = s["model"]
    out.append(f"\nmodel\n  sent          {mm['sent']}")
    out.append(f"  record        {mm['record'] or '(no model record names it)'}")
    if mm["deployment"]:
        for k, v in mm["deployment"].items():
            out.append(f"  {k:<13} {json.dumps(v) if isinstance(v, dict) else v}")
    out.append(f"  provider      {mm['provider']}")
    out.append(f"  server        {mm['server'] or '(not recorded)'}")
    out.append(f"  build         {mm['build'] or '(none recorded: a hosted model has no digest)'}")
    out.append("\nsettings the arm sent")
    for k, v in s["sent"].items():
        out.append(f"  {k:<22} {v}")
    if s["not_sent"]:
        out.append(f"  (bookkeeping, not sent: {', '.join(s['not_sent'])})")
    for k, v in s["record_settings_not_sent"].items():
        out.append(f"  NOTE: the record sets {k}: {v}; this arm did not send it (it names no model_record)")
    out.append("\ndeclared")
    for part, kv in s["declared"].items():
        for k, v in kv.items():
            out.append(f"  {part}.{k:<14} {v}")
    out.append("\nwhat the system reported per item")
    for k, vs in s["reported"].items():
        out.append(f"  {k:<22} {', '.join(vs)}")
    if not s["reported"]:
        out.append("  (nothing: the adapter records no _meta)")
    out.append(f"\nadapter         {s['adapter'].get('id')} {s['adapter'].get('sha256') or ''}".rstrip())
    out.append(f"harness         {s['harness']['version']} {s['harness']['commit'] or ''}".rstrip())
    c = s.get("capture_check")
    if c is not None:
        _say_capture(c, out)
    return "\n".join(out)


_RUN_COLUMNS = (
    "run_id",
    "system_id",
    "dataset_id",
    "created_at",
    "build_ref",
    "dirty",
    "directory",
    "scores",
)


def _dirt_of(build: dict[str, Any]) -> dict[str, Any]:
    from evaluation_harness import _reads  # noqa: PLC0415

    return _reads.dirt_fields(build)


def runs_list(label: str | None = None) -> dict[str, Any]:
    """The runs read under `label` (the plain runs by default), each with its build and its scores; the labels present."""
    from evaluation_harness._common import BOOKKEEPING_PREFIXES, data_rel  # noqa: PLC0415
    from evaluation_harness._runs import left_out_of  # noqa: PLC0415
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    label = label or ""
    everything = [(sd, rec, model_runs.label(sd, rec)) for sd, rec in model_runs.scored(label_is=None)]
    read_as = [(sd, rec) for sd, rec, lab in everything if lab == label]
    metrics = model_runs.read_arms(read_as)[0]
    left = left_out_of(read_as)
    return {
        "label": label,
        "labels": sorted({lab for _sd, _rec, lab in everything} - {label}, key=lambda x: (x != "", x)),
        **({"left_out": left} if left else {}),
        **({"stopped": stopped} if not label and (stopped := _stopped_runs()) else {}),
        "count": len(metrics),
        "runs": [
            {
                "run_id": m["run_id"],
                "system_id": m.get("system_id"),
                "dataset_id": m["dataset_id"],
                "arm": model_runs.arm_of(d, m),
                "created_at": m.get("created_at"),
                "build_ref": (m.get("build") or {}).get("ref"),
                "dirty": (m.get("build") or {}).get("dirty"),
                **_dirt_of(m.get("build") or {}),
                "directory": data_rel(model_runs.run_of(d)),
                "scores": {
                    k: v for k, v in sorted(m["scores"].items()) if not k.startswith(BOOKKEEPING_PREFIXES)
                },
                **_coverage_note(d, m["scores"]),
                **_joined_note(d, m, model_runs),
            }
            for d, m in metrics
        ],
    }


def run_show(run: str) -> dict[str, Any]:
    """One run's record as run.json holds it, with its state, the number of its scores and, of a stopped run, `stopped`."""
    from evaluation_harness._common import die  # noqa: PLC0415
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    rec = model_runs.run(run)
    if not rec:
        die(f"no run {run!r} (`evh run list` names them)", "not-found")
    scores = len(model_runs.scores_of(run))
    first = model_runs.first_score(run)  # a finished run's build, with what it read, is its score's
    build = ((model_runs.record(first) if first else None) or rec).get("build") or {}
    out: dict[str, Any] = {
        "run_id": run,
        "state": "finished" if scores else "unfinished",
        "scores": scores,
        "build_ref": build.get("ref"),
        "dirty": build.get("dirty"),
        **_dirt_of(build),
    }
    for k in ("system_id", "dataset_id", "purpose", "started_at", "stopped", "failed_items"):
        if rec.get(k) is not None:
            out[k] = rec[k]
    return out


def say_run_show(r: dict[str, Any]) -> str:
    """run-show's answer as text: the run's lines, then the whole error of a run that stopped and of each failed item."""
    no_score = " (no score: stopped before it finished, or still running)"
    lines = [
        f"run {r['run_id']}: {r['state']}" + (f" ({r['scores']} score(s))" if r["scores"] else no_score),
        f"  system {r.get('system_id')}  dataset {r.get('dataset_id')}  build {r.get('build_ref')}  started {r.get('started_at')}",
    ]
    if r.get("dirt"):
        lines.append(f"  {r['dirt']}")
    if st := r.get("stopped"):
        lines += [
            "",
            f"stopped: {st['type']}" + (f" (HTTP {st['status']})" if "status" in st else ""),
            st["message"],
        ]
        for c in st.get("chain") or []:
            lines += ["", f"caused by {c['type']}:", c["message"]]
        if "body" in st:
            lines += ["", "response body:", st["body"]]
    if r.get("failed_items"):
        lines += ["", f"{len(r['failed_items'])} failed item(s):"]
        lines += [f"  {f['item_id']}: {f['error']}" for f in r["failed_items"]]
    return "\n".join(lines)


def _stopped_runs() -> list[dict[str, Any]]:
    """The runs that hold a run.json and no score: stopped before they finished, or still running (nothing on disk
    tells the two apart)."""
    from evaluation_harness._common import data_rel  # noqa: PLC0415
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    out = []
    for rid in model_runs.run_ids():
        rec = None if model_runs.scores_of(rid) else model_runs.run(rid)
        if rec and rec.get("system_id") and rec.get("dataset_id"):
            out.append(
                {
                    "run_id": rid,
                    "system_id": rec["system_id"],
                    "dataset_id": rec["dataset_id"],
                    "directory": data_rel(model_runs.run_dir(rid)),
                }
            )
    return out


def _say_stopped_runs(stopped: list[dict[str, Any]]) -> list[str]:
    """The runs with no score, each with the command that resumes it and the directory to delete instead."""
    from evaluation_harness._common import how  # noqa: PLC0415

    n = len(stopped)
    said = f"{n} runs stopped before finishing (or are still running)"
    if n == 1:
        said = "1 run stopped before finishing (or is still running)"
    lines = [
        f"{said}: no scores, so not listed above. Resume each (items already done are not called again), or delete it:"
    ]
    for s in stopped:
        lines.append(
            "  "
            + how(
                f"evh run create --system {s['system_id']} --dataset {s['dataset_id']} --resume {s['run_id']}",
                f'make run-create SYSTEM={s["system_id"]} DATASET={s["dataset_id"]} ARGS="--resume {s["run_id"]}"',
            )
        )
        lines.append(f"    or delete {s['directory']}")
    return lines


def _coverage_note(d: Any, scores: dict[str, Any]) -> dict[str, Any]:
    """`{"coverage": {metric: {"items": n, "of": rows}}}` for each metric a score holds on some of its items only: its mean
    is over those, and the listing says how many (a metric on every item, and a run-level one with no per-item values,
    need no note)."""
    from evaluation_harness._common import BOOKKEEPING_PREFIXES  # noqa: PLC0415
    from evaluation_harness._runs import item_rows, score_of  # noqa: PLC0415

    rows = list(item_rows(d, strict=False, meta=False))
    held = {
        k: sum(1 for r in rows if score_of(r, k) is not None)
        for k in scores
        if not k.startswith(BOOKKEEPING_PREFIXES)
    }
    part = {k: {"items": n, "of": len(rows)} for k, n in held.items() if 0 < n < len(rows)}
    return {"coverage": part} if part else {}


def _joined_note(d: Any, m: dict[str, Any], model_runs: Any) -> dict[str, Any]:
    """`{"joined": {"of": run, "differs": [...]}}` for a repeat read in the arm of the run it repeats, when the harness
    build it ran on differs from that run's: said where the arm's runs are listed, never a reason to read them apart."""
    found = model_runs.joined(d, m)
    return {"joined": {"of": found[0], "differs": found[1]}} if found and found[1] else {}


def say_runs_list(r: dict[str, Any]) -> str:
    """runs-list's answer as text: a line a run, the dirty builds marked, the other labels named."""
    from evaluation_harness._common import how  # noqa: PLC0415

    stopped = r.get("stopped") or []
    if not r["runs"]:
        if stopped:
            return "\n".join(_say_stopped_runs(stopped))
        return "no runs yet — " + how(
            "start with `evh run create --system <id> --dataset <id>` (docs/GUIDE.md)", "try:  make demo"
        )
    out = [f"{'run_id':44} {'dataset_id':18} {'build':14} scores"]
    for m in r["runs"]:
        scores = "  ".join(
            f"{k}={_num(v)}"
            + (f" (n={c['items']}/{c['of']})" if (c := (m.get("coverage") or {}).get(k)) else "")
            for k, v in m["scores"].items()
        )
        dirty = "?" if m["dirty"] is None else "*" if m["dirty"] else " "
        out.append(
            f"{m['run_id']:44} {m['dataset_id']:18} {(m['build_ref'] or '?')[:12]}{dirty} {scores}"
            + (f"  [{m['dirt']}]" if m.get("dirt") else "")
        )
    if any(m["dirty"] for m in r["runs"]):
        out.append("\n  * = produced by a dirty tree; its build ref does not describe what ran")
    if any(m["dirty"] is None for m in r["runs"]):
        out.append(
            ("" if any(m["dirty"] for m in r["runs"]) else "\n")
            + "  ? = the tree was not checked (EVAL_BUILD_REF set, or an imported run); whether it was dirty is unknown"
        )
    if r["labels"]:
        out.append(f"  also present under --label: {', '.join(repr(x) for x in r['labels'])}")
    out.extend(
        f"  {m['run_id']} is read in the arm of {m['joined']['of']}, and its {', '.join(m['joined']['differs'])} differs"
        for m in r["runs"]
        if m.get("joined")
    )
    out.extend(f"  WARNING: {line}." for line in r.get("left_out") or [])
    if stopped:
        out.extend(["", *_say_stopped_runs(stopped)])
    return "\n".join(out)


def _size(n: int | None) -> str:
    if n is None:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return ""


@contextlib.contextmanager
def _data_refusals() -> Iterator[None]:
    """The data page's refusals, as the model's own."""
    from evaluation_harness import _data_page  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    try:
        yield
    except _data_page.Refused as exc:
        raise Problem(str(exc), exc.kind) from None


def data_ls(path: str | None = None, find: str | None = None, offset: int = 0) -> dict[str, Any]:
    """What the project keeps under data/: the overview, a folder's listing, or the files whose path holds `find`."""
    from evaluation_harness import _data_page  # noqa: PLC0415

    with _data_refusals():
        if find:
            return {"search": _data_page.search(find), "find": find}
        if not path:
            return {"overview": _data_page.overview()}
        return {"listing": _data_page.listing(path, offset or 0)}


def say_data_ls(r: dict[str, Any]) -> str:
    """data-ls's answer as text."""
    out: list[str] = []
    if "search" in r:
        hits = r["search"]
        out += list(hits["paths"])
        if hits["total"] > len(hits["paths"]):
            out.append(f"... and {hits['total'] - len(hits['paths'])} more")
        out.append(f"{hits['total']} file(s) match {r['find']!r}")
    elif "overview" in r:
        o = r["overview"]
        where = f" · {o['database']} ({_size(o['database_bytes'])})" if o["database"] else ""
        out.append(f"store: {o['store']}{where}")
        out.append("\nsettings (edit them with evh data set; delete with evh data delete)")
        out += [f"  {s['folder']:<16} {s['files']:>6}  {s['kind']}" for s in o["settings"]]
        out.append("\ndata (written by evh commands; read-only here)")
        out += [f"  {d['folder']:<16} {d['files']:>6}  {d['kind']}" for d in o["data"]]
    else:
        ls = r["listing"]
        for e in ls["entries"]:
            if e["type"] == "run":
                done = "" if e["finished"] else "  (not finished)"
                out.append(f"  {e['name']}/  run · {e['dataset']} · {e['items']} item(s) · {e['made']}{done}")
            elif e["type"] == "folder":
                out.append(f"  {e['name']}/  {e['files']} file(s)")
            else:
                out.append(f"  {e['name']}  {_size(e['size'])}  {e['modified']}")
        shown = len(ls["entries"])
        more = (
            f" (from {ls['offset'] + 1}; --offset {ls['offset'] + shown} for the next)"
            if ls["total"] > ls["offset"] + shown
            else ""
        )
        out.append(f"{ls['path']}: {ls['total']} entr(ies){more}")
    return "\n".join(out)


def data_show(path: str, text: bool = False, fields: bool = False) -> dict[str, Any]:
    """One file of the project's data: its text, size, date and hash; with `fields`, a setting's fields; with `text`,
    the answer says only its text."""
    from evaluation_harness import _data_page, _settings_form  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    with _data_refusals():
        f = _data_page.show(path)
        if fields:
            if not f["editable"]:
                raise Problem(
                    f"{f['path']} is not a setting: it has no fields to show (text shows it)", "bad-argument"
                )
            return {"file": f, "values": _settings_form.values_of(f["path"])}
    if text and f["text"] is None:
        raise Problem(f"{f['path']} is binary ({f['size']} bytes): it has no text to show", "bad-argument")
    return {"file": f, "text_only": bool(text)}


def setting_history(kind: str, id: str) -> dict[str, Any]:
    """The setting's saves, newest first."""
    import importlib  # noqa: PLC0415

    from evaluation_harness import _visibility  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    if kind not in _HISTORY:
        raise Problem(f"no setting kind {kind!r}: one of {', '.join(_HISTORY)}", "bad-argument")
    mod, name = _HISTORY[kind]
    entity = getattr(importlib.import_module(f"evaluation_harness.model.{mod}"), name)
    entity.get(id)
    # a save holds what the record was: shown as the record itself is (a prompt, a key, this machine's paths)
    return {"kind": kind, "id": id, "saves": [_visibility.public_params(s) for s in entity.history(id)]}


def say_setting_history(r: dict[str, Any]) -> str:
    """setting-history's answer as text: one save a line."""
    if not r["saves"]:
        return f"{r['kind']} {r['id']}: no saves recorded"
    return "\n".join(f"{s['at']}  {s['by']}  {'made' if s['was'] is None else 'changed'}" for s in r["saves"])


def say_data_show(r: dict[str, Any]) -> str:
    """data-show's answer as text."""
    from evaluation_harness import _settings_form  # noqa: PLC0415

    f = r["file"]
    if "values" in r:
        out = [
            f"{key}: {value if not isinstance(value, (dict, list)) else ('{}' if isinstance(value, dict) else '[]')}"
            for key, value in _settings_form.flat(r["values"])
        ]
        out.append(
            f"\n{f['path']} · {f['setting_kind']} · change a field with evh data set {f['path']} --set KEY=VALUE"
        )
        return "\n".join(out)
    if r.get("text_only"):
        return f["text"].rstrip("\n")
    out = [f["text"] if f["text"] is not None else f"binary, {f['size']} bytes"]
    out.append(f"\n{f['path']} · {f['size']} bytes · {f['modified']} · sha256 {f['sha256'][:12]}")
    if f["editable"]:
        note = f" · {f['runs_made']} run(s) were made with this system" if "runs_made" in f else ""
        out.append(
            f"a setting: its fields with --fields; change one with evh data set {f['path']} --set KEY=VALUE{note}"
        )
    else:
        out.append(f"written by {f['written_by']}; not edited here")
    return "\n".join(out)


def _card_text(record: dict) -> str:
    """The card as a reader reads it: what, where from, then each answered question."""
    from evaluation_harness import _card, _licences  # noqa: PLC0415

    src = record.get("source") or {}
    lic = record.get("licence")
    lines = [
        f"{record['dataset_id']}  version {record.get('version')}  ({len(record.get('items') or [])} items)",
        record.get("description") or "",
        "licence: " + (f"{lic}  {_licences.url(lic) or ''}".rstrip() if lic else "(not given)"),
        "source: "
        + (
            "  ".join(str(x) for x in (src.get("provider"), src.get("ref"), src.get("url")) if x)
            or "(not recorded)"
        )
        + (f"  revision {src['revision']}" if src.get("revision") else ""),
    ]
    card = record.get("card") or {}
    lines.append(f"\ncard: {len(card)} of {len(_card.QUESTIONS)} questions answered")
    for k, q in _card.QUESTIONS.items():
        if k in card:
            lines.append(f"  {q}\n    {card[k]}")
    if len(card) < len(_card.QUESTIONS):
        lines.append("  answer the rest: evh dataset set --card-template, then --card FILE")
    return "\n".join(lines) + "\n"


def dataset_card(dataset: str, format: str = "text", creator: str | None = None) -> dict[str, Any]:
    """A dataset's card as text, as Croissant (a JSON document) or as a Hugging Face README."""
    from evaluation_harness import _croissant, _fields, _hf_readme, _store  # noqa: PLC0415
    from evaluation_harness._common import DATASETS, dataset_id_ok, read_json  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    if format not in ("text", "croissant", "hf-readme"):
        raise Problem(f"format: one of text, croissant, hf-readme; got {format!r}", "bad-argument")
    with refusing():
        f = DATASETS / f"{dataset_id_ok(dataset)}.json"
        if not _store.is_file(f):
            raise Problem(f"no dataset {dataset!r} (evh dataset list lists them)", "not-found")
        record = read_json(f)
    missing: list[str] = []
    if format == "text":
        card: Any = _card_text(record)
    elif format == "hf-readme":
        card = _hf_readme.readme(record)
    else:
        fs = _fields.load_fieldset(record["fieldset"]) if record.get("fieldset") else None
        types = {x["name"]: x["type"] for x in (fs or {}).get("fields") or []}
        card, missing = _croissant.export(record, f, record.get("source_dir") or "", types, creator)
    return {"dataset_id": dataset, "format": format, "card": card, "missing": list(missing)}


def say_dataset_card(r: dict[str, Any]) -> str:
    """dataset-card's answer as text: the card as it is written (a Croissant document as JSON)."""
    card = r["card"]
    return (card if isinstance(card, str) else json.dumps(card, indent=2, ensure_ascii=False)).rstrip("\n")


def print_dataset_card(dataset: str, format: str = "text", creator: str | None = None) -> int:
    """dataset-card on the terminal: the card on stdout, as a file to redirect; what Croissant asks for on stderr."""
    import sys  # noqa: PLC0415

    r = dataset_card(dataset, format, creator)  # a Problem is the command's refusal (ops/cli.py)
    if r["missing"]:
        print(
            f"{dataset}: Croissant asks for {', '.join(r['missing'])}, which the record does not give: left out"
            + (" (--creator names who made it)" if "creator" in r["missing"] else ""),
            file=sys.stderr,
        )
    print(say_dataset_card(r))
    return 0


def dataset_items(dataset: str, item: str | None = None) -> dict[str, Any]:
    """A dataset's profile (data/profiles/<id>.json): its shape and a row an item; one item and its text when it is here.
    A public server's call on a `text: hidden` dataset: ids and lengths only."""
    from evaluation_harness import _common, _exposure, _items, _visibility  # noqa: PLC0415
    from evaluation_harness.dataset_profile import load_profile  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    with refusing():
        p = load_profile(dataset)
    if _visibility.public() and _visibility.hidden(dataset):
        if item:
            raise Problem(f"{dataset} is `text: hidden`: no item is shown here", "not-public")
        p = _visibility.public_profile(p)
    if (
        _visibility.public()
    ):  # a profile written --with-text carries item text: a public server serves none (L2)
        p = {**p, "rows": [{k: v for k, v in r.items() if k != "text"} for r in p["rows"]]}
    if not item:
        return p
    _exposure.read_by_harness(
        p["dataset_id"],
        [r["item_id"] for r in p["rows"] if r["item_id"].startswith(item)],
        "dataset-items --item",
    )
    rows = [dict(r) for r in p["rows"] if r["item_id"].startswith(item)]
    if not rows:
        raise Problem(f"no item {item!r} in {p['dataset_id']}", "not-found")
    record = _items.meta(p["dataset_id"]).get("record") or {"dataset_id": p["dataset_id"]}
    for r in (
        rows
    ):  # its text when it is here, as the printed form shows it; a byte item says what it is, never its bytes
        local = _common.item_path(p["dataset_id"], r["item_id"])
        if local and "bytes" not in r and not _items.is_bytes(record):
            r["text"] = _items.text_of(local, record, r["item_id"])
    return {**p, "rows": rows, "item": item}


def say_dataset_items(p: dict[str, Any]) -> str:
    """dataset-items' answer as text: the profile, and with an item its text."""
    from evaluation_harness.dataset_profile import render  # noqa: PLC0415

    with refusing():
        return render(p, p.get("item"))


def search(text: list[str]) -> dict[str, Any]:
    """The catalog's search over datasets, arms, reference sets, metrics and goals: the best 40 hits, as the page ranks them."""
    from evaluation_harness import catalog_build as cb  # noqa: PLC0415
    from evaluation_harness.ops.views import _view  # noqa: PLC0415

    A, by_ds = _view()
    words = " ".join(text).lower().split()

    def score(x: dict) -> int:
        # The page's ranking: a word in the title counts more than one in the description.
        t = x["t"].lower()
        return sum(
            4 if t.startswith(w) else 3 if w in t else 1 if w in x["d"].lower() else 0 for w in words
        ) + (x["k"] == "goal")

    hits = sorted(
        (x for x in cb.search_index(A, by_ds) if all(w in x["s"] for w in words)), key=score, reverse=True
    )[:40]
    return {"words": words, "hits": [{k: x[k] for k in ("k", "t", "d", "id") if k in x} for x in hits]}


_SEE = {
    "dataset": lambda x: f"evh dataset show {x['t']}",
    "arm": lambda x: f"evh comparison show --runs {x.get('id', x['t'])}",
    "reference": lambda x: "evh reference show " + " ".join(x["t"].split("/", 1)),
    "metric": lambda x: f"evh metric show {x['t']}",
    "goal": lambda x: f"evh goal show {x.get('id', x['t'])}",
}


def say_search(r: dict[str, Any]) -> str:
    """search's answer as text: a line a hit, with the command that shows it."""
    if not r["hits"]:
        return "No match."
    return "\n".join(
        _console.table_text(
            ["kind", "name", "about", "see it with"],
            [[x["k"], x["t"], x["d"], _SEE[x["k"]](x)] for x in r["hits"]],
        )
    )


def search_status(r: dict[str, Any]) -> int:
    """1 when nothing matched."""
    return 0 if r["hits"] else 1
