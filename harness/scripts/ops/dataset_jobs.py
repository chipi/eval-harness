"""The commands that work on datasets, as operations that run as jobs (RFC-032 step 9 P3, step 4): create, describe,
materialize, profile, split, unseal, extend, publish, the counts a held-out side may show, the pick list, the exposure
register and the field sets proposed from a source. Each is a POST on its resource and answers 202 with the job; its body
is the command's own (`evaluation_harness.<module>:body`). The converted ones — preview, materialize, set, pick, allow-counts, unseal, extend, publish, propose,
heldout-add, heldout-check — answer a typed result, rendered by their `say_`; the rest still print and answer the exit
code."""

from __future__ import annotations

from evaluation_harness.ops import shapes
from evaluation_harness.ops.registry import Op

#: dataset-preview's answer: the source's own description and its first items as the source gives them.
_CREATE = {
    "type": "object",
    "required": ["mode", "dataset_id", "path"],
    "properties": {
        "mode": {
            "enum": ["made", "fields", "lineage"],
            "description": "a dataset made (from a folder, a manifest or a source), its fields updated, or its lineage recorded",
        },
        "dataset_id": {"type": "string"},
        "path": {"type": "string", "description": "the dataset's record, relative to the project"},
        "items": {"type": "integer"},
        "provider": {"type": ["string", "null"], "description": "made from a source: its provider"},
        "lineage": {
            "type": ["object", "null"],
            "description": "what it changed against the dataset it is made from",
            "required": ["dataset_id", "added", "removed", "changed"],
            "properties": {
                "dataset_id": {"type": "string", "description": "the dataset it is made from"},
                **{
                    k: {"type": "array", "items": {"type": "string"}} for k in ("added", "removed", "changed")
                },
            },
        },
        "answers": {
            "type": ["object", "null"],
            "description": "made from a source with answers: the label set they were written as",
            "required": ["set", "n_items", "column"],
            "properties": {
                "set": {"type": "string"},
                "n_items": {"type": "integer"},
                "column": {"type": "string"},
            },
        },
        "next": {"type": "string", "description": "made: the command that fetches its items"},
        "before": {"type": ["string", "integer", "null"], "description": "lineage: its version before"},
        "version": {"type": ["string", "integer", "null"], "description": "lineage: its version now"},
    },
}
_PROFILE = {
    "type": "object",
    "required": ["path", "profile"],
    "properties": {
        "path": {"type": "string", "description": "where the profile is written"},
        "profile": shapes.record(
            "the profile: the items, their lengths, the gold's shape, a link per item",
            {"dataset_id": {"type": "string"}, "items_sha256": {"type": "string"}},
        ),
    },
}
_SPLIT = {
    "type": "object",
    "required": [
        "dataset_id",
        "sides",
        "validation",
        "test",
        "items",
        "split_by",
        "test_share",
        "references",
    ],
    "properties": {
        "dataset_id": {"type": "string", "description": "the dataset split"},
        "sides": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["dataset_id", "items", "sealed"],
                "properties": {
                    "dataset_id": {"type": "string"},
                    "items": {"type": "integer"},
                    "sealed": {
                        "type": "boolean",
                        "description": "no run, score or label until it is unsealed",
                    },
                },
            },
        },
        "validation": {"type": "integer"},
        "test": {"type": "integer"},
        "items": {"type": "integer", "description": "the parent's items"},
        "split_by": {"type": "string"},
        "test_share": {"type": "number"},
        "references": {
            "type": "array",
            "description": "each of the parent's references, carried onto a side: promoted there, kept as it was, or "
            "left for after the side is unsealed (with the command that promotes it then)",
            "items": {
                "type": "object",
                "required": ["side", "reference", "command", "outcome"],
                "properties": {
                    "side": {"type": "string"},
                    "reference": {"type": "string"},
                    "command": {"type": "string"},
                    "outcome": {"enum": ["promoted", "kept", "sealed"]},
                    "promoted": {"description": "promoted: what reference-promote answered"},
                },
            },
        },
    },
}
_PREVIEW = {
    "type": "object",
    "required": ["source", "described", "items", "written"],
    "properties": {
        "source": {"type": "string", "description": "the source that was read"},
        "described": shapes.record(
            "the source's own description: where it is pinned (source), its licence, its features"
        ),
        "items": {
            "type": "array",
            "description": "the first items as the source gives them",
            "items": {
                "type": "object",
                "required": ["item_id"],
                "properties": {
                    "item_id": {"type": "string"},
                    "text": {
                        "type": "string",
                        "description": "the item's text, cut to a few hundred characters",
                    },
                    "chars": {"type": "integer", "description": "the text's full length"},
                    "file": {"type": "string", "description": "the file the item points at, by name"},
                    "source_url": {"type": "string"},
                    "answer": {"type": "string"},
                    "row": {"description": "the source's own row for the item"},
                    "fields": shapes.keyed("the item's fields, by field name", True),
                },
            },
        },
        "written": {"type": "boolean", "description": "always false: a preview writes nothing under data/"},
    },
}

#: dataset-materialize's answer: where the verified copy is, and whether this call built it.
_MATERIALIZE = {
    "type": "object",
    "required": ["dataset_id", "path", "n_items", "rebuilt"],
    "properties": {
        "dataset_id": {"type": "string"},
        "path": {"type": "string", "description": "the materialized/ directory"},
        "n_items": {"type": "integer", "description": "the dataset's items"},
        "rebuilt": {
            "type": "boolean",
            "description": "false when the copy was already there and nothing was done (--force rebuilds)",
        },
    },
}

#: dataset-set's answer: what changed on the record (or that nothing did), or the card's questions to fill.
_SET = {
    "type": "object",
    "properties": {
        "template": {
            "type": "string",
            "description": "the card's questions as YAML, to fill (--card-template); nothing is written",
        },
        "dataset_id": {"type": "string"},
        "said": {
            "type": "array",
            "items": {"type": "string"},
            "description": "what changed, one phrase per change; empty when nothing did",
        },
        "written": {"type": "boolean", "description": "whether the record was rewritten"},
        "note": {
            "type": ["string", "null"],
            "description": "a caveat beside the change (a validation side stays selection only)",
        },
        "version": {"type": "string", "description": "the dataset's version, unchanged"},
    },
}

#: dataset-pick's answer: the picks written to the list, or the drops.
_PICK = {
    "type": "object",
    "required": ["action", "dataset_id", "items"],
    "properties": {
        "action": {"type": "string", "enum": ["pick", "drop"]},
        "dataset_id": {"type": "string", "description": "the production dataset the items come from"},
        "items": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the item ids picked or dropped",
        },
        "targets": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the governed datasets the picks are for (sorted; empty: no target yet)",
        },
        "tags": shapes.keyed("the pick's tags, as KEY=VALUE gave them", {"type": "string"}),
    },
}

#: heldout-allow-counts' answer: the fields the side's counts may now show.
_COUNTS = {
    "type": "object",
    "required": ["dataset_id", "allowed", "already"],
    "properties": {
        "dataset_id": {"type": "string"},
        "allowed": {
            "type": "array",
            "items": {"type": "string"},
            "description": "every field the counts may be grouped by, the added one last",
        },
        "already": {
            "type": "boolean",
            "description": "true when the field was already allowed: nothing written",
        },
        "reason": {"type": "string", "description": "why the field was added, as the person said it"},
    },
}

#: heldout-unseal's answer: the look taken, and the systems the side is now open to.
_UNSEAL = {
    "type": "object",
    "required": ["dataset_id", "system", "against", "look_number", "level", "newly_opened", "opened"],
    "properties": {
        "dataset_id": {"type": "string"},
        "system": {"type": "string", "description": "the candidate the side is opened to"},
        "against": {"type": "string", "description": "the arm its hypothesis names"},
        "look_number": {"type": "integer", "description": "which look at this held-out side this is"},
        "level": {"type": "number", "description": "the one-sided level decisions on it are tested at"},
        "commit": {
            "type": ["string", "null"],
            "description": "the commit that named the hypothesis in advance (null for a database system)",
        },
        "why": {
            "type": ["string", "null"],
            "description": "why no commit speaks for the system, when none does",
        },
        "newly_opened": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the systems this unseal opened (empty when both were already open)",
        },
        "opened": {
            "type": "array",
            "items": {"type": "string"},
            "description": "every system the side is open to",
        },
    },
}

#: dataset-extend's answer: the new version's file, its item counts, and what it changed against the dataset it came from.
_EXTEND = {
    "type": "object",
    "required": ["dataset_id", "dataset", "path", "n_items", "from_v1", "added", "lineage", "hidden"],
    "properties": {
        "dataset_id": {"type": "string", "description": "the new version's id (--as)"},
        "dataset": {"type": "string", "description": "the dataset it was extended"},
        "path": {"type": "string", "description": "the new version's file, under the project's data/"},
        "n_items": {"type": "integer", "description": "the new version's items"},
        "from_v1": {"type": "integer", "description": "how many of them came from the dataset extended"},
        "added": {
            "type": "array",
            "description": "the picks that became items of the new version",
            "items": {
                "type": "object",
                "required": ["item_id", "from"],
                "properties": {
                    "item_id": {"type": "string"},
                    "from": {"type": "string", "description": "the dataset the item was picked from"},
                    "capture": {
                        "type": ["string", "null"],
                        "description": "the capture the pick names, when it named one",
                    },
                    "note": {"type": ["string", "null"], "description": "the pick's own note"},
                },
            },
        },
        "lineage": {
            "type": "object",
            "description": "the ids the new version adds to, removes from and changes against the dataset it came from",
            "required": ["dataset_id", "added", "removed", "changed"],
            "properties": {
                "dataset_id": {"type": "string", "description": "the dataset it came from"},
                "added": {"type": "array", "items": {"type": "string"}},
                "removed": {"type": "array", "items": {"type": "string"}},
                "changed": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "the ids kept with other bytes",
                },
            },
        },
        "hidden": {
            "type": "boolean",
            "description": "true when an item's text stays hidden (a picked dataset had it hidden)",
        },
    },
}

#: dataset-publish's answer: where the dataset went, its revision, its visibility and its url.
_PUBLISH = {
    "type": "object",
    "required": ["dataset_id", "to", "repo", "revision", "private", "url", "n_items", "at"],
    "properties": {
        "dataset_id": {"type": "string"},
        "to": {"type": "string", "description": "the source that published it (huggingface, folder, ...)"},
        "repo": {"type": "string", "description": "the repository the dataset's files went to"},
        "revision": {"type": "string", "description": "the revision the source named for it"},
        "private": {"type": "boolean", "description": "true when the source kept it from public view"},
        "url": {"type": "string", "description": "where to read it, as the source gives the link"},
        "n_items": {"type": "integer", "description": "the items published"},
        "at": {"type": "string", "description": "when it was published (ISO 8601)"},
    },
}

#: fieldset-propose's answer: the field set proposed from a source's features, and where it went when it was accepted.
_PROPOSE = {
    "type": "object",
    "required": ["fieldset", "written", "path", "n_fields", "text"],
    "properties": {
        "fieldset": {
            "type": "object",
            "description": "the proposal as a field set: its id, its description and its fields",
            "required": ["fieldset_id", "description", "fields"],
            "properties": {
                "fieldset_id": {"type": "string"},
                "description": {"type": "string"},
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "type", "description"],
                        "properties": {
                            "name": {"type": "string"},
                            "type": {
                                "type": "string",
                                "description": "text, integer, number, choice, date, datetime, ...",
                            },
                            "values": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "a choice's values, as the sample gave them",
                            },
                            "description": {
                                "type": "string",
                                "description": "the source's feature it came from",
                            },
                        },
                    },
                },
            },
        },
        "written": {
            "type": "boolean",
            "description": "true with --write: the file under data/fields/ was written",
        },
        "path": {
            "type": ["string", "null"],
            "description": "the field set's file when it was written, else null (a dry run writes nothing)",
        },
        "n_fields": {"type": "integer", "description": "the fields proposed"},
        "text": {"type": "string", "description": "the proposal as YAML, to read before accepting it"},
    },
}

#: heldout-add's answer: what the register took, and how much of the side that leaves exposed.
_ADD = {
    "type": "object",
    "required": ["dataset_id", "added", "already", "exposed", "items"],
    "properties": {
        "dataset_id": {"type": "string", "description": "the held-out side the reads were recorded for"},
        "added": {"type": "integer", "description": "the reads written to the register"},
        "already": {"type": "integer", "description": "the reads the register already had"},
        "exposed": {
            "type": "integer",
            "description": "the items now exposed, left out of every score on the side",
        },
        "items": {"type": "integer", "description": "the side's items"},
    },
}

#: heldout-check's answer: how much of the side the project's public repos name, and what the register lacks.
_CHECK = {
    "type": "object",
    "required": ["dataset_id", "items", "repos", "named", "new", "out", "sealed_at"],
    "properties": {
        "dataset_id": {"type": "string", "description": "the held-out side that was checked"},
        "items": {"type": "integer", "description": "the side's items, whose ids were searched for"},
        "repos": {"type": "integer", "description": "the public repos searched"},
        "named": {"type": "integer", "description": "the items a public repo names after their time"},
        "new": {"type": "integer", "description": "the ones the exposure register lacks (a leak: exit 6)"},
        "out": {
            "type": ["string", "null"],
            "description": "the TSV the leaks went to (--out, and only when there is one), for heldout-add --from",
        },
        "sealed_at": {
            "type": ["string", "null"],
            "description": "when the side was sealed: a naming before it is the side's own making, not a leak",
        },
    },
}

OPS = (
    Op("dataset-preview", "work", "what a dataset source holds: its description and first items, before a dataset is made from it; writes nothing",
       "POST", "/source-previews", "evaluation_harness.source_preview:body", "evaluation_harness.source_preview:say_preview",
       locks=(), required=("source",), output=_PREVIEW, inputs={
           "source": {"type": "string", "x-metavar": "NAME", "description": "the dataset source: folder, manifest, huggingface, kaggle, zenodo, openml, croissant, the project's own (data/dataset_sources/NAME.py) or path/to/source.py:Class", "pattern": "^[a-z0-9][a-z0-9_]*$"},
           "query": {"type": "string", "default": "{}", "description": "what to read, as JSON (each source says its keys), as dataset-create --query takes it"},
           "rows": {"type": "integer", "default": 5, "minimum": 1, "maximum": 50, "description": "how many items to show"},
       }),
    Op("dataset-create", "work", "freeze a dataset: item list + per-item sha256",
       "POST", "/datasets/{dataset}", "evaluation_harness.dataset_create:body",
       "evaluation_harness.dataset_create:say_create", output=_CREATE,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, tool_hidden=("source_dir",), required=("dataset_id",), inputs={
           "dataset_id": {"type": "string", "description": "lowercase_with_underscores"},
           "source_dir": {"type": "string", "format": "path", "description": "the folder the items are read from (default: the project's data/sources/<dataset id>)"},
           "glob": {"type": "string", "default": "*", "description": "which files under --source-dir are items"},
           "exclude": {"type": "array", "items": {"type": "string"}, "description": "files under --source-dir that --glob matched and are not items, a glob matched as --glob is (repeatable): an export manifest beside the items"},
           "recursive": {"type": "boolean", "description": "descend into subdirectories of --source-dir (off by default: a corpus fetched into a subdirectory of the source dir is not swallowed into this dataset)"},
           "limit": {"type": "integer", "description": "take only the first N files of --source-dir (sorted) — a smoke cut"},
           "tag": {"type": "array", "items": {"type": "string"}, "description": "tag every item (repeatable)"},
           "description": {"type": "string", "default": "", "description": "what the dataset is"},
           "licence": {"type": "string", "description": "the dataset's licence: an id from evh dataset licences, unknown, or LicenseRef-<name> (optional)"},
           "use": {"type": "string", "enum": ["evidence", "selection"], "description": "selection: the dataset is for choosing a checkpoint, prompt or setting, never for evidence (its runs leave the cross-dataset views and cannot be promoted); default evidence"},
           "include_docs": {"type": "boolean", "description": "also treat README files as items (they are skipped by default)"},
           "content": {"type": "string", "enum": ["text", "bytes"], "description": "what the items are: text (the default; every item must be valid UTF-8) or bytes (pictures and other files that are not text: never decoded, and the adapter's call_system must take the item); a dataset made --from another keeps its content unless this says otherwise"},
           "force": {"type": "boolean", "description": "overwrite an existing dataset"},
           "from": {"type": "string", "x-metavar": "DATASET_ID", "description": "the dataset this version is made from: recorded with the items added, removed and changed"},
           "fieldset": {"type": "string", "description": "the field set (data/fields/<id>.yaml) that declares the items' fields"},
           "fields": {"type": "string", "format": "path", "description": "a .csv or .jsonl of field values, one row per item_id", "x-file": "upload"},
           "fields_from_item": {"type": "boolean", "description": "the items are JSON objects: read each field's value from the item itself (its key of the field's name, or the field's `from` JSON pointer; `reduce: count` takes a list's length); needs --fieldset, not with --fields; with --update-fields, read from the dataset's frozen items"},
           "manifest": {"type": "string", "format": "path", "description": "a .csv or .jsonl of items: item_id, source_url [, source_sha256] [, field columns]", "x-file": "upload"},
           "source": {"type": "string", "x-metavar": "NAME", "description": "read the items from a dataset source: folder, manifest, huggingface, kaggle, zenodo, openml, croissant, the project's own (data/dataset_sources/NAME.py) or path/to/source.py:Class", "pattern": "^[a-z0-9][a-z0-9_]*$"},
           "query": {"type": "string", "default": "{}", "description": "with --source: what to read, as JSON (each source says its keys; \"answer\": COLUMN names the expected answer's column)"},
           "answer_set": {"type": "string", "description": "with --source and an answer column in the query: the label set the dataset's own answers are written as (source `dataset`; default: answers), to promote to a reference with reference-promote"},
           "update_fields": {"type": "boolean", "description": "replace the field values of an existing dataset; its items must be unchanged"},
           "lineage_only": {"type": "boolean", "description": "with --from: record which dataset an existing one was made from, its items untouched (a dataset already cited by runs gains the link; its version follows from it)"},
       }),
    Op("dataset-set", "work", "change a dataset's licence, description, use (evidence or selection), readers or content (text or bytes), never its items or version",
       "POST", "/dataset-descriptions", "evaluation_harness.dataset_describe:body", "evaluation_harness.dataset_describe:say_set",
       locks=(("dataset:{dataset_id}", True),), required=(), output=_SET, inputs={
           "dataset_id": {"type": "string", "description": "the dataset"},
           "licence": {"type": "string", "description": "an id from evh dataset licences, unknown, LicenseRef-<name>, or none to clear it"},
           "description": {"type": "string", "description": "a new description"},
           "use": {"type": "string", "enum": ["evidence", "selection"], "description": "selection: the dataset is for choosing a checkpoint, prompt or setting, never for evidence (its runs leave the cross-dataset views and cannot be promoted); evidence takes the mark off"},
           "card": {"type": "string", "format": "path", "description": "a YAML or JSON card (from --card-template): it replaces the card", "x-file": "upload"},
           "card_template": {"type": "boolean", "description": "answer the card's questions as YAML to fill"},
           "content": {"type": "string", "enum": ["text", "bytes"], "description": "what the items are: text (refused while an item is not valid UTF-8) or bytes (never decoded: pictures and other files; the adapter's call_system must take the item). Settles a dataset made before 0.9.0, which has none"},
           "readers": {"type": "string", "description": "the systems that may be called on this dataset's items, comma-separated ids or globs (a_v1,b_*); a judge is judge:<scorer_id>/<judge_id>; open clears them and lets any system read it (an empty value and none are refused). Decides who may call, not who may see it"},
       }),
    Op("dataset-materialize", "work", "hash-checked working copy of a dataset",
       "POST", "/datasets/{dataset}/materialize", "evaluation_harness.materialize:body", "evaluation_harness.materialize:say_materialize",
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id",), output=_MATERIALIZE, inputs={
           "dataset_id": {"type": "string", "description": "the dataset"},
           "force": {"type": "boolean", "description": "rebuild even if it exists"},
       }),
    Op("dataset-profile", "work", "what is inside a dataset: items, lengths, the gold's shape, a link per item (text only with --with-text)",
       "POST", "/datasets/{dataset}/profile", "evaluation_harness.dataset_profile:body",
       "evaluation_harness.dataset_profile:say_profile", output=_PROFILE,
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset"},
           "with_text": {"type": "boolean", "description": "add each item's text (only when git has committed every item's file)"},
       }),
    Op("dataset-split", "work", "split a dataset into <id>_validation and <id>_test, stable across versions",
       "POST", "/datasets/{dataset}/split", "evaluation_harness.dataset_split:body",
       "evaluation_harness.dataset_split:say_split", output=_SPLIT,
       locks=(), locks_fn="evaluation_harness.ops.locks:split_locks", parts={"dataset": "dataset_id"}, required=("dataset_id",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset to split"},
           "test": {"type": "number", "description": "the test share, between 0 and 1 (or --at with --split-by time)"},
           "split_by": {"type": "string", "enum": ["hash", "time"], "default": "hash", "description": "the split rule"},
           "key": {"type": "string", "description": "an item field: hash all items with one value to one side, or the time field for --split-by time"},
           "seed": {"type": "integer", "default": 0, "description": "with --split-by hash: the seed (default 0)"},
           "at": {"type": "string", "description": "with --split-by time: the boundary, an ISO time; items at or after it are the test side (instead of --test)"},
           "seal": {"type": "boolean", "description": "seal the test side: no run, score or label on it until evh heldout unseal names a candidate system with a committed hypothesis"},
           "count_by": {"type": "string", "description": "with --seal: item fields a counts-only report (evh heldout counts) may group the held-out side by, comma-separated; fixed now, so whoever reads the counts does not choose what they show (RFC-031)"},
           "force": {"type": "boolean", "description": "overwrite the two datasets if nothing cites them yet"},
       }),
    Op("heldout-unseal", "decision", "open a sealed test side to one candidate system whose hypothesis is committed (one look)",
       "POST", "/datasets/{dataset}/unseal", "evaluation_harness.dataset_unseal:body", "evaluation_harness.dataset_unseal:say_unseal",
       locks=(), locks_fn="evaluation_harness.ops.locks:split_locks", why="reason", parts={"dataset": "dataset_id"}, required=("dataset_id", "system", "reason",), output=_UNSEAL, inputs={
           "dataset_id": {"type": "string", "description": "the sealed dataset (a split's test side)"},
           "system": {"type": "string", "description": "the candidate system: its id"},
           "reason": {"type": "string", "description": "why this candidate, and why now: a sentence"},
           "confirm_extra_look": {"type": "boolean", "description": "past the set's limit of looks (RFC-029): the person's consent to look again (an agent cannot)"},
       }),
    Op("heldout-allow-counts", "decision", "allow one more field in a held-out side's counts: a person's decision, recorded (RFC-031)",
       "POST", "/datasets/{dataset}/sealed-counts/allow", "evaluation_harness.dataset_seal_counts:body", "evaluation_harness.dataset_seal_counts:say_counts",
       locks=(("dataset:{dataset_id}", True),), why="reason", parts={"dataset": "dataset_id"}, required=("dataset_id", "add", "reason",), output=_COUNTS, inputs={
           "dataset_id": {"type": "string", "description": "the held-out side"},
           "add": {"type": "string", "description": "the item field to allow"},
           "reason": {"type": "string", "description": "why the counts need it"},
       }),
    Op("dataset-extend", "work", "the next version of a dataset: its items and the picks you choose",
       "POST", "/datasets/{dataset}/extend", "evaluation_harness.dataset_extend:body",
       "evaluation_harness.dataset_extend:say_extend",
       locks=(("dataset:{dataset_id}", True), ("picks", True)), one_of=("picks", "pick",), exclusive=(("picks", "pick",), ), required=("dataset", "dataset_id",), output=_EXTEND, inputs={
           "dataset": {"type": "string", "description": "the governed dataset this version grows from (V1)"},
           "dataset_id": {"type": "string", "description": "the new version's id (V2)"},
           "picks": {"type": "boolean", "description": "every pick waiting for V1"},
           "pick": {"type": "array", "items": {"type": "string"}, "description": "one pick: ITEM, or DATASET:ITEM (repeatable)"},
           "description": {"type": "string", "description": "what this version is"},
       }),
    Op("dataset-publish", "work", "publish a dataset to a new repo (Hugging Face), private first, read back and checked by sha256",
       "POST", "/datasets/{dataset}/publish", "evaluation_harness.dataset_publish:body",
       "evaluation_harness.dataset_publish:say_publish",
       locks=(("dataset:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id", "to",), output=_PUBLISH, inputs={
           "dataset_id": {"type": "string", "description": "the dataset to publish"},
           "to": {"type": "string", "x-metavar": "SOURCE", "description": "the source that writes it (huggingface)", "pattern": "^[a-z0-9][a-z0-9_]*$"},
           "query": {"type": "string", "default": "{}", "description": "where to write it, as JSON (huggingface: {\"repo\": \"owner/name\"})"},
       }),
    Op("fieldset-propose", "work", "a field set proposed from a dataset source's features, for a person to accept (--write)",
       "POST", "/fieldset-proposals", "evaluation_harness.fieldset_propose:body",
       "evaluation_harness.fieldset_propose:say_propose",
       locks=(), required=("source", "fieldset_id",), output=_PROPOSE, inputs={
           "source": {"type": "string", "description": "a dataset source, as dataset-create --source names one", "pattern": "^[a-z0-9][a-z0-9_]*$"},
           "query": {"type": "string", "default": "{}", "description": "what to read, as JSON"},
           "fieldset_id": {"type": "string", "description": "the field set's id (data/fields/<id>.yaml)"},
           "sample": {"type": "integer", "default": 200, "description": "items read to find the choices (default 200)"},
           "max_choices": {"type": "integer", "default": 20, "description": "at most this many values make a choice (default 20)"},
           "write": {"type": "boolean", "description": "write data/fields/<id>.yaml; refused when it exists"},
       }),
    Op("dataset-pick", "work", "pick production items for the next version of governed datasets, or drop a pick",
       "POST", "/datasets/{dataset}/picks", "evaluation_harness.pick:body", "evaluation_harness.pick:say_pick",
       locks=(("picks", True),), parts={"dataset": "dataset_id"}, required=("dataset_id", "item",), output=_PICK, inputs={
           "dataset_id": {"type": "string", "description": "the dataset the items are in (usually a production one)"},
           "item": {"type": "array", "items": {"type": "string"}, "description": "an item to pick (repeatable)"},
           "targets": {"x-flag": "--for", "type": "array", "items": {"type": "string"}, "description": "a dataset it may join (repeatable)"},
           "tag": {"type": "array", "items": {"type": "string"}, "description": "KEY=VALUE, to group candidates (repeatable)"},
           "note": {"type": "string", "default": "", "description": "why it is worth keeping"},
           "drop": {"type": "boolean", "description": "take these items off the waiting list"},
       }),
    Op("heldout-add", "work", "record reads of a held-out side's items: each is left out of every later score on it (RFC-031)",
       "POST", "/datasets/{dataset}/exposure", "evaluation_harness.exposure_add:body",
       "evaluation_harness.exposure_add:say_add",
       locks=(("exposure:{dataset_id}", True),), parts={"dataset": "dataset_id"}, required=("dataset_id",), output=_ADD, inputs={
           "dataset_id": {"type": "string", "description": "the held-out side"},
           "item": {"type": "array", "items": {"type": "string"}, "description": "an item read (repeatable)"},
           "what": {"type": "string", "description": "what was read: \"decision and reason\", \"label in a test fixture\", ..."},
           "at": {"type": "string", "description": "when it was read (ISO 8601; default: now)"},
           "read_by": {"type": "string", "description": "who read it: person:NAME or agent:NAME (default: who records it, as --by says)"},
           "from": {"type": "string", "format": "path", "description": "a TSV of reads (item_id, what, and optionally by, at)", "x-file": "upload"},
       }),
    Op("heldout-check", "work", "search the project's public repos for a held-out side's item ids: leaks the register lacks (RFC-031)",
       "POST", "/exposure/check", "evaluation_harness.exposure_check:body",
       "evaluation_harness.exposure_check:say_check", status="evaluation_harness.exposure_check:check_status",
       locks=(), required=("dataset_id",), output=_CHECK, inputs={
           "dataset_id": {"type": "string", "description": "the held-out side"},
           "out": {"type": "string", "format": "path", "description": "write the leaks not in the register as a TSV for exposure-add --from", "x-file": "artifact"},
       }),
)  # fmt: skip
