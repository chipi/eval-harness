"""The commands that make labels, references, captures and runs from outside, as operations that run as jobs (RFC-032 step 9
P3, step 5): a sheet of items to label (an artifact), a filled sheet or a label folder read back (an upload), labels from a
run or from a capture's outcomes, the reference sets promoted from labels, runs imported from another tool, a capture of a
production system's records and what is made from one. Each is a POST on its resource and answers 202 with the job."""

from __future__ import annotations

from evaluation_harness.ops import outcomes, shapes
from evaluation_harness.ops.registry import Op
from evaluation_harness.ops.run_jobs import _RUN_WRITTEN

_SHEET_IMPORT = {
    "type": "object",
    "required": ["dataset_id", "kind", "by", "labels", "judged", "tags"],
    "properties": {
        "dataset_id": {"type": "string"},
        "kind": {"type": "string", "description": "who filled it: a person, a model, a rule"},
        "by": {"type": ["string", "null"]},
        "labels": shapes.record(
            "the label set written: its name, its labels and the sheet's rows", null=True
        ),
        "judged": shapes.record(
            "the judged scores written under their runs: the scorer, the scores, the judgements, the metric and "
            "the arms",
            null=True,
        ),
        "tags": shapes.record(
            "the tag set written: its name, the outputs tagged, the runs and the failure-mode list", null=True
        ),
    },
}
_RUN_IMPORT = {
    "type": "object",
    "required": [
        "run_id",
        "dir",
        "items",
        "scores",
        "again",
        "reference_id",
        "label_as",
        "cover",
        "metrics",
        "primary_metric",
        "hypothesis",
    ],
    "properties": {
        "run_id": {"type": "string"},
        "dir": {"type": "string", "description": "the run's folder"},
        "items": {"type": "integer", "description": "the items it has scores on"},
        "scores": {
            "type": "object",
            "additionalProperties": {"type": "number"},
            "description": "each metric's mean",
        },
        "again": {"type": "boolean", "description": "a run scored again against another reference (--onto)"},
        "reference_id": {"type": ["string", "null"]},
        "label_as": {"type": ["string", "null"], "description": "again: what its scores are read as"},
        "cover": {"type": "string", "description": "the items it covers, in words"},
        "metrics": {"type": "integer"},
        "primary_metric": {"type": "string"},
        "hypothesis": {
            "type": ["string", "null"],
            "description": "the hypothesis named in advance, in words",
        },
    },
}
_DATASET_FROM_CAPTURE = {
    "type": "object",
    "required": ["dataset_id", "path", "n_items", "kept", "records", "lineage", "next"],
    "properties": {
        "dataset_id": {"type": "string"},
        "path": {"type": "string", "description": "the dataset's record, relative to the project"},
        "n_items": {"type": "integer"},
        "kept": {"type": "integer", "description": "the capture's records chosen"},
        "records": {"type": "integer", "description": "the capture's records"},
        "lineage": {
            "type": ["object", "null"],
            "description": "what it changed against the version it is made from",
            "required": ["dataset_id", "added", "removed", "changed"],
            "properties": {
                "dataset_id": {"type": "string", "description": "the dataset it is made from"},
                **{
                    k: {"type": "array", "items": {"type": "string"}} for k in ("added", "removed", "changed")
                },
            },
        },
        "next": {"type": "string", "description": "the command that fetches its items"},
    },
}
_LABEL_FROM_CAPTURE = {
    "type": "object",
    "required": [
        "dataset_id",
        "set",
        "labelled",
        "items",
        "counts",
        "as_of",
        "reproduced",
        "reproduced_by",
        "relabel",
        "from_set",
    ],
    "properties": {
        "dataset_id": {"type": "string"},
        "set": {"type": "string"},
        "labelled": {"type": "integer"},
        "items": {"type": "integer", "description": "the dataset's items"},
        "counts": {
            "type": "object",
            "additionalProperties": {"type": "integer"},
            "description": "why the rest have no label: skipped, unmatched, not_mature, no_record, gone (and matched)",
        },
        "as_of": {"type": ["string", "null"], "description": "the time the outcomes are read as of"},
        "reproduced": shapes.record(
            "what a replay kept of the labels; empty without one",
            {
                "reproduced": {"type": "integer"},
                "approximate": {"type": "integer"},
                "not_reproduced": {"type": "integer"},
                "left_out": {"type": "array", "items": {"type": "string"}},
            },
            null=True,
        ),
        "reproduced_by": {"type": ["string", "null"]},
        "relabel": shapes.record(
            "against the set relabelled: kept, added, changed after maturing", null=True
        ),
        "from_set": {"type": ["string", "null"], "description": "the set relabelled"},
    },
}
_CAPTURE_RESTORE = {
    "type": "object",
    "required": ["capture", "records", "path", "scrubbed", "code_note", "datasets"],
    "properties": {
        "capture": {"type": "string"},
        "records": {"type": "integer", "description": "the records restored, every hash checked"},
        "path": {"type": "string"},
        "scrubbed": {"type": "boolean", "description": "scrubbed again with the recorded command"},
        "code_note": {
            "type": "string",
            "description": "a note on the importer's code, when it changed; empty when not",
        },
        "datasets": {
            "type": "array",
            "items": {"type": "string"},
            "description": "a line per dataset made from it",
        },
    },
}
_LABEL_FROM_RUN = {
    "type": "object",
    "required": ["kind"],
    "properties": {
        "kind": {
            "enum": ["written", "rebuilt"],
            "description": "a label set written, or a kept-out set's texts rebuilt",
        },
        "dataset_id": {"type": "string"},
        "set": {"type": "string"},
        "n_items": {"type": "integer"},
        "run": {"type": "string", "description": "the run the labels are from"},
        "rebuild": {
            "type": ["string", "null"],
            "description": "the command that rebuilds its texts, when they are kept out",
        },
        "path": {"type": "string", "description": "rebuilt: the set's folder"},
        "rebuilt": {"type": "integer", "description": "rebuilt: the texts written"},
    },
}


#: Production's recorded system written and run: the system, its file, its run's runs and the exit it ends on.
_ARM_FROM_CAPTURE = {
    "type": "object",
    "required": ["exit", "system", "path", "runs"],
    "properties": {
        "exit": {"type": "integer", "description": "its run's exit: 0, 7 when it scored no item"},
        "system": {"type": "string", "description": "the recorded system written (--as)"},
        "path": {"type": "string", "description": "its file, data/systems/<as>.yaml"},
        "runs": {
            "type": "array",
            "items": _RUN_WRITTEN,
            "description": "its run, as run-create answers it",
        },
    },
}

#: A reference promoted (or a kept-out one's texts rebuilt): what it holds, what it was promoted from, and whose.
PROMOTED = {
    "type": "object",
    "required": ["kind", "reference", "path", "labels"],
    "properties": {
        "kind": {"enum": ["promoted", "rebuilt"]},
        "reference": {"type": "string", "description": "<tier>/<name>"},
        "path": {"type": "string"},
        "labels": {"type": "string", "description": "the label set promoted: <dataset>/<set>"},
        "items": {"type": "integer"},
        "of": {"type": "integer", "description": "the dataset's items"},
        "tier": {"type": "string", "enum": ["gold", "silver"]},
        "source": {"type": "string", "description": "whose labels they are, in words"},
        "several": {
            "type": "object",
            "additionalProperties": {"type": "integer"},
            "description": "labels that accept more than one answer, by their answers",
        },
        "kept_out": {"type": "boolean", "description": "its texts are kept out of git, as its label set's"},
        "rebuilt": {"type": "integer", "description": "rebuilt: the texts written"},
    },
}
_ADD_METRICS = {
    "type": "object",
    "required": ["run_id", "metrics", "items", "items_in_run", "scores", "file"],
    "properties": {
        "run_id": {"type": "string"},
        "metrics": {"type": "array", "items": {"type": "string"}, "description": "the metrics added"},
        "items": {"type": "integer", "description": "the run's items they cover"},
        "items_in_run": {"type": "integer"},
        "scores": {
            "type": "object",
            "additionalProperties": {"type": "number"},
            "description": "each metric's mean",
        },
        "file": {"type": "string", "description": "where they are, under data/"},
    },
}
_CAPTURE_CREATE = {
    "type": "object",
    "required": ["capture", "path", "importer", "records", "since_capture", "skipped", "late", "sample"],
    "properties": {
        "capture": {"type": "string"},
        "path": {"type": "string", "description": "the capture's folder"},
        "importer": {"type": "string"},
        "records": {"type": "integer", "description": "the records kept"},
        "since_capture": {"type": ["string", "null"], "description": "the capture this one continues"},
        "skipped": {"type": "integer", "description": "records the capture it continues already had"},
        "late": {"type": "integer", "description": "records older than since, kept with --late"},
        "sample": {
            "type": ["object", "null"],
            "description": "the sample drawn; null for a whole read",
            "required": ["rate", "seed", "read", "kept"],
            "properties": {
                "rate": {"type": "number"},
                "seed": {"type": "integer"},
                "read": {"type": "integer"},
                "kept": {"type": "integer"},
            },
        },
    },
}
_LABEL_SHEET = {
    "type": "object",
    "required": ["dataset_id", "path", "rows", "items"],
    "properties": {
        "dataset_id": {"type": "string"},
        "path": {"type": "string", "description": "the sheet written"},
        "rows": {"type": "integer", "description": "the items on it"},
        "items": {"type": "integer", "description": "the dataset's items"},
    },
}
_SHEET_EXPORT = {
    "type": "object",
    "required": ["kind", "dataset_id", "path", "rows"],
    "properties": {
        "kind": {
            "enum": ["plain", "tags", "blind"],
            "description": "a sheet to read or label, to tag, or to judge blind",
        },
        "dataset_id": {"type": "string"},
        "path": {"type": "string", "description": "the sheet written"},
        "rows": {"type": "integer"},
        "columns": {"type": "integer", "description": "plain: its columns"},
        "fill": {"type": ["string", "null"], "description": "the column to fill: label, pick or scores"},
        "arms": {"type": "integer", "description": "tags and blind: the arms beside each item"},
        "key": {"type": "string", "description": "tags and blind: the key file, kept apart from the sheet"},
        "left_out": {"type": "integer", "description": "blind: rows left out for too few outputs"},
        "modes": {"type": "string", "description": "tags: the failure-mode list"},
        "mode_ids": {"type": "array", "items": {"type": "string"}},
    },
}
_MANIFEST = {
    "type": "object",
    "required": ["reference_id", "path", "n_items", "tier", "dataset_id", "promoted_from"],
    "properties": {
        "reference_id": {"type": "string", "description": "<tier>/<name>"},
        "path": {"type": "string", "description": "the manifest written"},
        "n_items": {"type": "integer"},
        "tier": {"type": "string", "enum": ["gold", "silver"]},
        "dataset_id": {"type": "string", "description": "the dataset it is a reference set for"},
        "promoted_from": {"type": "string", "description": "whose labels they are, in words"},
    },
}
_IMPORTER_CHECK = {
    "type": "object",
    "required": ["importer", "records", "checks", "failed"],
    "properties": {
        "importer": {"type": "string"},
        "records": {"type": "integer", "description": "how many records the first read gave"},
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["ok", "check", "detail"],
                "properties": {
                    "ok": {"type": "boolean"},
                    "check": {"type": "string", "description": "what was checked"},
                    "detail": {"type": "string", "description": "what failed; empty when it passed"},
                },
            },
        },
        "failed": {"type": "integer", "description": "how many checks failed (the command exits 6 on any)"},
    },
}
_LABEL_IMPORT = {
    "type": "object",
    "required": ["dataset_id", "set", "n_items", "by"],
    "properties": {
        "dataset_id": {"type": "string"},
        "set": {"type": "string", "description": "the label set written"},
        "n_items": {"type": "integer", "description": "the labels in it"},
        "rows": {"type": "integer", "description": "the sheet's rows (a sheet)"},
        "files": {"type": "integer", "description": "the folder's answer files (a folder)"},
        "by": {"type": ["string", "null"], "description": "who imported it"},
        "kind": {
            "enum": ["person", "rule", "dataset"],
            "description": "the set's source: a person, or a generator's rule or dataset labels",
        },
        "made_by": {
            "type": "string",
            "description": "the generator (a script and its commit), for a rule's or a dataset's labels",
        },
    },
}

OPS = (
    Op("label-sheet", "work", "a sheet of a dataset's items to label, with what production or an arm decided",
       "POST", "/datasets/{dataset}/label-sheets", "evaluation_harness.label_sheet:body",
       "evaluation_harness.label_sheet:say_sheet", output=_LABEL_SHEET,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id", "out",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset whose items the sheet lists"},
           "out": {"type": "string", "format": "path", "description": "the sheet to write (.csv)", "x-file": "artifact"},
           "items": {"type": "string", "enum": ["unlabelled", "all", "disagree"], "default": "unlabelled", "description": "which items: those with no label yet, all, or those the runs disagree on"},
           "item": {"type": "array", "items": {"type": "string"}, "description": "exactly this item (repeatable)"},
           "runs": {"type": "string", "default": "", "description": "runs (or systems) whose decisions the sheet shows, comma-separated"},
           "propose": {"type": "string", "description": "a label set (by name, on this dataset) or a run whose answers are proposed"},
           "choices": {"type": "string", "description": "the allowed answers, comma-separated (e.g. file,dismiss,escalate): written into the label column's header; label-import refuses any other"},
       }),
    Op("label-import", "work", "a filled label sheet as a person's label set",
       "POST", "/datasets/{dataset}/label-sets/{set}", "evaluation_harness.label_import:body",
       "evaluation_harness.label_import:say_import", output=_LABEL_IMPORT,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("sheet", "dataset_id", "set",), inputs={
           "sheet": {"type": "string", "format": "path", "description": "the filled sheet (.csv, as label-sheet writes it), or a folder of <item_id>.txt", "x-file": "upload"},
           "dataset_id": {"type": "string", "description": "the dataset the labels are on"},
           "set": {"type": "string", "description": "the label set's name (lowercase, _ . -)"},
           "guideline": {"type": "string", "format": "path", "description": "a file: the instructions the labeller followed (its path and sha256 are recorded)", "x-file": "upload"},
           "kind": {"type": "string", "enum": ["person", "rule", "dataset"], "default": "person", "description": "who made the labels: a person (default), or a script: `rule` (a mapping over recorded outcomes) or `dataset` (a planted defect's label, known by construction); the last two need --made-by"},
           "made_by": {"type": "string", "description": "with --kind rule or dataset: the generator, a script and its commit (recorded as source.made_by; --by stays who imported it)"},
       }),
    Op("sheet-import", "work", "a sheet filled elsewhere, read back: labels as a label set, picks or scores as judged runs",
       "POST", "/datasets/{dataset}/sheets/import", "evaluation_harness.sheet_import:body",
       "evaluation_harness.sheet_import:say_import", output=_SHEET_IMPORT,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("sheet", "dataset_id",), inputs={
           "sheet": {"type": "string", "format": "path", "description": "the filled sheet (.csv)", "x-file": "upload"},
           "dataset_id": {"type": "string", "description": "the dataset the sheet is of"},
           "kind": {"type": "string", "enum": ["person", "model"], "default": "person", "description": "who filled it (default: person)"},
           "set": {"type": "string", "description": "the label set's name, for a filled `label` column"},
           "scorer": {"type": "string", "description": "the name of the judged scores (read as judged/<scorer>; key <scorer>@none under each arm's run), for `pick`/`score:`"},
           "tags": {"type": "string", "description": "the tag set's name, for filled `failure_modes:` columns (data/tags/<dataset>/<name>/)"},
           "modes": {"type": "string", "description": "with --tags: the failure-mode list the tags name (data/failure-modes/<id>.yaml)"},
           "key": {"type": "string", "format": "path", "description": "the sheet's key (default: sheet.key.json beside it)", "x-file": "upload"},
           "export_job": {"type": "string", "pattern": "^[0-9]{8}T[0-9]{6}-[0-9a-f]{6}$", "description": "the sheet-export job that wrote the sheet: its key is read where that job kept it, so a blind sheet's key never leaves the project (not with --key)"},
           "guideline": {"type": "string", "format": "path", "description": "with --set, a file: the instructions the labeller followed (its path and sha256 are recorded)", "x-file": "upload"},
       }),
    Op("sheet-export", "work", "a dataset's sheet written as a CSV to fill in: what each run wrote and scored beside every item, the columns to fill (--fill label|pick|scores|tags)",
       "POST", "/datasets/{dataset}/sheets", "evaluation_harness.sheet_export:body",
       "evaluation_harness.sheet_export:say_export", output=_SHEET_EXPORT,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id", "runs", "csv"), inputs={
           "dataset_id": {"type": "string", "description": "the dataset whose items are the rows"},
           "runs": {"type": "string", "description": "runs: run ids or system ids (their latest run on the dataset), comma-separated; the first is production's"},
           "csv": {"type": "string", "format": "path", "x-metavar": "FILE", "description": "the CSV to write (UTF-8 with the mark Excel needs); a blind fill's key is written beside it (sheet.key.json), and a job keeps the key: its files never serve one", "x-file": "artifact"},
           "metric": {"type": "string", "description": "default: the metric that decides on the dataset: its goal's measure, else the arms' primary metric"},
           "label": {"type": "string", "default": "", "description": "the label system ids are looked up under (default: the plain arm)"},
           "where": {"type": "array", "items": {"type": "string"}, "x-metavar": "FIELD:VALUE", "description": "FIELD:VALUE or FIELD:LO..HI, keep only matching items (repeatable)"},
           "disagree": {"type": "boolean", "description": "only the items where a run decided differently from the first"},
           "split": {"type": "boolean", "description": "only the items the candidates (the runs after the first) decided differently among themselves"},
           "wrong_against": {"type": "string", "x-metavar": "SET", "description": "only the items where the first run's decision is not this label set's (SET or DATASET/SET)"},
           "new_vs": {"type": "string", "x-metavar": "DATASET", "description": "only the items with a field value this dataset has never had"},
           "unlabelled": {"type": "boolean", "description": "only the items no label set labels yet"},
           "judge_disagrees": {"type": "boolean", "description": "only the items where a judge on a validation disagrees with the people's ratings (its term of the validation figure is under chance)"},
           "scores_only": {"type": "boolean", "description": "leave the runs' outputs out, keep their scores"},
           "fill": {"type": "string", "enum": ["label", "pick", "scores", "tags"], "description": "add the columns to fill. label: label, also right, note. pick, scores: the outputs as blind columns A, B, C... shuffled per row, a key beside the sheet (sheet.key.json), the rubric as its first row; tags: a failure_modes column beside each arm's output (with --modes), a key beside the sheet; evh sheet import --sheet reads it back"},
           "modes": {"type": "string", "description": "with --fill tags: the failure-mode list the tags name (data/failure-modes/<id>.yaml)"},
           "choices": {"type": "string", "description": "with --fill label: the allowed answers, comma-separated (e.g. file,dismiss,escalate), written into the label column's header"},
           "seed": {"type": "integer", "description": "with --fill pick or scores: the shuffle's seed (default 0)"},
           "rubric": {"type": "string", "format": "path", "description": "with --fill pick or scores: a file saying what to judge (default: a plain one)", "x-file": "upload"},
           "scale": {"type": "string", "description": "with --fill scores: the scores' range, LO..HI (default 1..5)"},
       }),
    Op("label-from-run", "work", "a finished run's outputs as a model's label set (calls nothing)",
       "POST", "/runs/{run}/label-sets", "evaluation_harness.label_from_run:body",
       "evaluation_harness.label_from_run:say_from_run", output=_LABEL_FROM_RUN,
       locks=(), locks_fn="evaluation_harness.ops.locks:run_dataset_locks", required=("run", "set",), inputs={
           "run": {"type": "string", "description": "the run whose outputs become the labels"},
           "set": {"type": "string", "description": "the label set's name (lowercase, _ . -)"},
           "guideline": {"type": "string", "format": "path", "description": "a file: the prompt or instructions the model labelled by (its path and sha256 are recorded)", "x-file": "upload"},
           "allow_cut_off": {"type": "boolean", "description": "keep outputs that stopped at max_tokens"},
           "allow_dirty": {"type": "boolean", "description": "a run from a dirty tree"},
           "allow_unknown_build": {"type": "boolean", "description": "a run whose build is unknown"},
           "not_redistributed": {"type": "boolean", "description": "keep the texts out of git (a .gitignore beside them); labels.json says how to rebuild them"},
       }),
    Op("label-from-capture", "work", "rules over a capture's recorded outcomes as a rule label set",
       "POST", "/captures/{capture}/label-sets", "evaluation_harness.label_from_capture:body",
       "evaluation_harness.label_from_capture:say_from_capture", output=_LABEL_FROM_CAPTURE,
       locks=(("dataset:{dataset_id}", True),), required=("dataset_id", "capture", "map", "set",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset whose items are labelled"},
           "capture": {"type": "string", "description": "the capture whose records hold the decisions (and outcomes)"},
           "map": {"type": "string", "format": "path", "description": "the mapping: YAML rules", "x-file": "upload"},
           "set": {"type": "string", "description": "the label set's name (lowercase, _ . -)"},
           "outcomes": outcomes.OUTCOMES,
           "from_set": {"type": "string", "description": "a relabel: keep this earlier set's labels and add what matured since"},
           "keep_vanished": {"type": "boolean", "description": "with --from-set: keep an earlier label today's rules no longer give (said), instead of refusing"},
           "reproduced_by": {"type": "string", "description": "a replay run at the recorded versions (RFC-030): keep a label only where it reproduces production's decision (with --production); a version dated by commit time counts as approximate (RFC-031 X2)"},
           "production": {"type": "string", "description": "with --reproduced-by: production's recorded run"},
           "action_field": {"type": "string", "description": "the record field holding production's action, for rules with under: action (RFC-031)"},
       }),
    Op("reference-promote", "decision", "promote a label set's labels to a reference set, at a tier, with a reason",
       "POST", "/datasets/{dataset}/references", "evaluation_harness.reference_promote:body",
       "evaluation_harness.reference_promote:say_promote", output=PROMOTED,
       locks=(("dataset:{dataset_id}", True),), why="reason", parts={"dataset": "dataset_id"}, required=("dataset_id", "labels", "tier", "reason",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset the reference set is for"},
           "labels": {"type": "string", "description": "SET (made on this dataset) or DATASET/SET"},
           "tier": {"type": "string", "enum": ["gold", "silver"], "description": ""},
           "reason": {"type": "string", "description": "why these labels are the yardstick (a sentence)"},
           "items": {"type": "array", "items": {"type": "string"}, "description": "only this item, by its id (repeatable; default all labelled)", "x-file": "no"},
           "name": {"type": "string", "description": "the reference set's name under its tier (default: the dataset's id)"},
       }),
    Op("reference-manifest", "decision", "the checksummed manifest of a reference set a fetch script built",
       "POST", "/references/manifest", "evaluation_harness.reference_manifest:body",
       "evaluation_harness.reference_manifest:say_manifest", output=_MANIFEST,
       locks=(("dataset:{dataset_id}", True),), why="reason", required=("reference_id", "source", "labelled_by", "reason",), inputs={
           "reference_id": {"type": "string", "description": "<tier>/<dataset_id>, e.g. gold/ag_news_200"},
           "source": {"type": "string", "description": "how to rebuild its text, e.g. examples/classification-ag-news/fetch.py"},
           "not_redistributed": {"type": "boolean", "description": "the text is not committed (its licence, or the project's choice); the manifest is"},
           "dataset_id": {"type": "string", "description": "the dataset it is a reference set for, when its name is not the dataset's (a second gold for one dataset)"},
           "labelled_by": {"type": "string", "description": "whose labels they are, e.g. \"the dataset's authors\""},
           "kind": {"type": "string", "enum": ["person", "model", "rule"], "default": "person", "description": "the labels' source"},
           "reason": {"type": "string", "description": "why these labels are the yardstick (a sentence)"},
       }),
    Op("run-import", "work", "per-item scores from another tool, as a run the tests can read",
       "POST", "/datasets/{dataset}/runs/import", "evaluation_harness.import_run:body",
       "evaluation_harness.import_run:say_import", output=_RUN_IMPORT,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id", "system_id", "scores", "primary_metric", "build_ref", "source", "scorer_id",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset the scores are on"},
           "system_id": {"type": "string", "description": "the arm's name, as tests will refer to it"},
           "scores": {"type": "string", "format": "path", "description": "JSONL: item_id + numeric metrics", "x-file": "upload"},
           "primary_metric": {"type": "string", "description": "the metric the run is judged by"},
           "asc": {"type": "boolean", "description": "lower is better for the primary metric"},
           "build_ref": {"type": "string", "description": "identity of the system that produced the outputs (commit, version, digest)"},
           "source": {"type": "string", "description": "where the outputs and scores came from"},
           "scorer_id": {"type": "string", "description": "the scoring code that produced the numbers; name it by the commit that last changed it (with --scorer-file, runs of one script read as one scorer whatever their ids; without it the id decides)"},
           "scorer_file": {"type": "array", "format": "path", "items": {"type": "string"}, "description": "a file of that scoring code (repeatable, in a fixed order); hashed by what it does, docstrings and comments not counted, and recorded as the instrument. Pass it: two runs that record equal hashes were scored by one scorer, whatever their scorer ids, and a comparison with a hash on one side only names the run with none", "x-file": "upload"},
           "reference_id": {"type": "string", "description": "the references the scores are against, e.g. gold/my_v1; a bare id, or one kept outside data/references, is recorded as given with a note (V16)"},
           "reference_tier": {"type": "string", "enum": ["gold", "silver"], "description": "the tier of the references the scores are against"},
           "metric_kind": {"type": "array", "items": {"type": "string"}, "x-metavar": "METRIC=KIND", "description": "quality | descriptive | cost | speed (repeatable)"},
           "allow_subset": {"type": "boolean", "description": "accept scores for only part of the dataset, recorded as coverage"},
           "run_id": {"type": "string", "description": "default: <system-id>_<timestamp>"},
           "onto": {"type": "string", "description": "an imported run already here: add these scores to it as another score, against --reference (a reference it is not scored against yet), instead of making a new run; the run stays one run"},
           "made_at": {"type": "string", "description": "when the run was made (ISO, with an offset): what a hypothesis in the system's file is tested against, committed before it to be named in advance; without it that is not determinable"},
           "goal": {"type": "string", "description": "the goal this run answers (data/goals/<goal_id>.yaml); required from the date data/goals/policy.yaml gives (one line there: required_from: YYYY-MM-DD; the file is yours to create)"},
       }),
    Op("run-add-metrics", "work", "per-item numbers a finished run never had, added to it as descriptive metrics (its results, fingerprint and scores unchanged; who added them and why recorded)",
       "POST", "/runs/{run}/metrics", "evaluation_harness.metrics_add:body",
       "evaluation_harness.metrics_add:say_added", output=_ADD_METRICS,
       locks=(), locks_fn="evaluation_harness.ops.locks:run_dataset_locks", required=("run", "scores", "why",), inputs={
           "run": {"type": "string", "description": "the finished run the metrics are added to"},
           "scores": {"type": "string", "format": "path", "description": "JSONL, as import-run reads it: item_id + a numeric column per metric (a key starting with _ is skipped); items of this run only", "x-file": "upload"},
           "why": {"type": "string", "description": "why these metrics are added and where they came from (recorded with who added them)"},
       }),
    Op("capture-create", "work", "keep a production system's records as a capture (data/captures/)",
       "POST", "/captures/{capture}", "evaluation_harness.capture:body",
       "evaluation_harness.capture:say_capture", output=_CAPTURE_CREATE,
       locks=(("captures", True),), required=("importer", "query", "capture",), inputs={
           "importer": {"type": "string", "description": "a built-in name or a project importer's name (a code file, path.py:Class, is never taken by a job)", "pattern": "^[a-z0-9][a-z0-9_]*$"},
           "query": {"type": "string", "description": "the importer's query: JSON (a file, @file.json, is never taken by a job)", "pattern": "^(?!@)"},
           "capture": {"type": "string", "description": "the capture's id: lowercase_with_underscores"},
           "since_capture": {"type": "string", "x-metavar": "CAPTURE", "description": "continue from an earlier capture"},
           "force": {"type": "boolean", "description": "replace an existing capture of the same id"},
           "late": {"type": "boolean", "description": "keep records older than the window's since, listed as late arrivals"},
           "sample_rate": {"type": "number", "x-metavar": "R", "description": "keep a share R (0 < R <= 1) of the records"},
           "seed": {"type": "integer", "description": "with --sample-rate: the seed, so the same sample is drawn again"},
       }),
    Op("capture-restore", "work", "read a capture's records again from its source, and the items of the datasets made from it, every hash checked",
       "POST", "/captures/{capture}/restore", "evaluation_harness.capture_restore:body",
       "evaluation_harness.capture_restore:say_restore", output=_CAPTURE_RESTORE,
       locks=(("captures", True),), required=("capture",), inputs={
           "capture": {"type": "string", "description": "the capture's id"},
           "query": {"type": "array", "description": "replace one key of the recorded query (repeatable), e.g. path=exports/decisions.jsonl", "items": {"type": "string"}, "x-metavar": "KEY=VALUE"},
           "force": {"type": "boolean", "description": "replace a records/ whose files do not match"},
       }),
    Op("dataset-from-capture", "work", "make a dataset version from a capture: choose records, freeze their bodies as items",
       "POST", "/captures/{capture}/datasets", "evaluation_harness.dataset_from_capture:body",
       "evaluation_harness.dataset_from_capture:say_from_capture", output=_DATASET_FROM_CAPTURE,
       locks=(("captures", False), ("dataset:{dataset_id}", True)), required=("capture", "dataset_id",), inputs={
           "capture": {"type": "string", "description": "the capture's id (data/captures/<id>)"},
           "dataset_id": {"type": "string", "description": "lowercase_with_underscores"},
           "from": {"type": "string", "x-metavar": "DATASET_ID", "description": "the version this one grows from"},
           "where": {"type": "array", "items": {"type": "string"}, "description": "FIELD:VALUE keeps matching records, FIELD!=VALUE drops them (repeatable; missing is \"\")"},
           "one_per": {"type": "string", "x-metavar": "FIELD", "description": "keep one record per value of this field, the newest"},
           "tag": {"type": "array", "description": "describe the dataset (source, environment, ...): KEY=VALUE (repeatable)", "items": {"type": "string"}, "x-metavar": "KEY=VALUE"},
           "dedup": {"type": "string", "enum": ["exact", "text"], "description": "drop records whose body repeats"},
           "fieldset": {"type": "string", "description": "the field set (data/fields/<id>.yaml) declaring the item fields"},
           "field": {"type": "array", "items": {"type": "string"}, "description": "a record field to keep as an item field (repeatable; default: every field the --fieldset declares)"},
           "hide_text": {"type": "boolean", "description": "text: hidden: none of its text on any public surface"},
           "description": {"type": "string", "default": "", "description": "what the dataset is"},
           "force": {"type": "boolean", "description": "overwrite an existing dataset nothing cites yet"},
       }),
    Op("arm-from-capture", "work", "production's recorded decisions as an arm, scored like any (no call)",
       "POST", "/captures/{capture}/arms", "evaluation_harness.arm_from_capture:body",
       "evaluation_harness.arm_from_capture:say_arm", output=_ARM_FROM_CAPTURE,
       status="evaluation_harness.arm_from_capture:arm_status",
       locks=(("captures", False), ("dataset:{dataset_id}", True), ("system:{as}", True)), required=("dataset_id", "capture", "as",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset the arm's run is on"},
           "capture": {"type": "string", "description": "the capture whose records hold production's decisions"},
           "as": {"type": "string", "description": "the system's id (e.g. production_2026_11_v1)"},
           "like": {"type": "string", "description": "the deployed system, by its id: its adapter is taken"},
           "field": {"type": "string", "description": "the record's field holding the output, when the adapter has no recorded_output"},
           "goal": {"type": "string", "description": "the goal its run is measured for"},
           "labels": {"type": "string", "x-metavar": "SET", "description": "score against this label set of the dataset (RFC-023)"},
       }),
    Op("capture-check-importer", "work", "check an importer: its records are well-formed, ids unique, two reads the same",
       "POST", "/importers/{importer}/check", "evaluation_harness.importer_check:body",
       "evaluation_harness.importer_check:say_check", output=_IMPORTER_CHECK,
       status="evaluation_harness.importer_check:check_status",
       locks=(), required=("importer", "query",), inputs={
           "importer": {"type": "string", "description": "a built-in name or a project importer's name (a code file, path.py:Class, is never taken by a job)", "pattern": "^[a-z0-9][a-z0-9_]*$"},
           "query": {"type": "string", "description": "the query: JSON (a file, @file.json, is never taken by a job)", "pattern": "^(?!@)"},
           "limit": {"type": "integer", "description": "check only the first N records"},
       }),
)  # fmt: skip
