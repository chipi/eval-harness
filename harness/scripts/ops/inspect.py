"""The inspector's per-item reads as operations (RFC-032 step 9): what the inspect command answered besides the comparison
(`comparison-show`): two per-item scores crossed (`comparison-crosstab`), every item's outputs or one item in full
(`comparison-items`, `--item`) and a dataset's sheet (`sheet-show`). The sheet as a CSV to fill in is the command
`sheet-export`, which writes a file.

Each answer is what `--json` always gave, the printed lines and tables in order and the command's named values; the command
line prints them as it always printed them."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from evaluation_harness.ops import said, shapes
from evaluation_harness.ops.registry import Op

_I = "evaluation_harness.ops.inspect"

_STR = {"type": "string"}
_STR_NULL = {"type": ["string", "null"]}
_INT = {"type": "integer"}
_STRS = {"type": "array", "items": _STR}


def _closed(required: list[str], properties: dict[str, Any]) -> dict[str, Any]:
    """An object with these fields, `required` naming those every answer has."""
    return {"type": "object", "required": required, "properties": properties}


_CELL = _closed(
    ["a", "b", "n", "diagonal", "item_ids"],
    {
        "a": _STR,
        "b": _STR,
        "n": _INT,
        "diagonal": {"type": "boolean"},
        "item_ids": _STRS,
        "k_of_n": shapes.keyed(
            "for flips, per item id: each side's passes of its repeats",
            _closed(["a", "b"], {"a": _STR, "b": _STR}),
        ),
    },
)
_GROUP = _closed(
    ["arm", "group", "items", "rows", "columns", "counts", "cells"],
    {
        "arm": _STR,
        "group": _STR_NULL,
        "items": _INT,
        "rows": _STRS,
        "columns": _STRS,
        "counts": {"type": "array", "items": {"type": "array", "items": _INT}},
        "cells": {"type": "array", "items": _CELL},
    },
)
_FLIPS = _closed(
    ["reduce", "sides", "left_out", "left_out_why", "flipped"],
    {
        "reduce": _STR,
        "sides": {
            "type": "array",
            "items": _closed(
                ["arm", "label", "repeats", "left_out"],
                {"arm": _STR, "label": _STR, "repeats": _INT, "left_out": _INT},
            ),
        },
        "left_out": _INT,
        "left_out_why": _STR,
        "flipped": _STRS,
    },
)
_ITEM_ROW = _closed(
    ["item_id", "item", "fields", "signals", "arms", "references", "labels"],
    {
        "item_id": _STR,
        "item": {"type": ["string", "null"], "description": "the item's own start"},
        "fields": shapes.keyed("per field name, the item's value", True),
        "signals": shapes.keyed("per signal the item carries, what it says of it", True),
        "arms": shapes.keyed(
            "per arm (by its token), its run of the item",
            _closed(
                ["run", "decision", "output", "scores", "meta"],
                {
                    "run": _STR,
                    "decision": True,
                    "output": True,
                    "scores": shapes.keyed("per metric, its score of the item", True),
                    "meta": shapes.record("the recorded facts of the call (`_meta`)", null=True),
                },
            ),
        ),
        "references": shapes.keyed("per reference id, its text", True),
        "labels": shapes.keyed("per label set, its label", True),
    },
)
_ONE_ITEM = _closed(
    ["item", "views", "fields"],
    {
        "item": {"type": "string", "description": "its id"},
        "views": shapes.keyed("per arm, what it shows of the item", shapes.record("the adapter's view")),
        "fields": {
            "type": "array",
            "items": shapes.record(
                "a field of the dataset and the item's value of it", {"name": _STR, "value": True}
            ),
        },
        "reference": _closed(
            ["id", "view"], {"id": _STR, "view": shapes.record("the reference's view", null=True)}
        ),
        "source": shapes.record("the item itself: its kind and text, or why there is none", null=True),
        "labels": {"description": "every label the item has"},
        "recorded": shapes.keyed("per arm whose output is production's recorded one, the capture", True),
        "verdicts": {"type": "array", "items": shapes.record("a judge's verdict on the item")},
    },
)
#: Two per-item scores crossed, per group (`groups`: each cell's count and items), or one metric's flips over two arms.
_CROSSTAB = {
    "type": "object",
    "required": ["crosstab"],
    "properties": {
        "crosstab": _closed(
            ["a", "b", "group", "group_match", "groups"],
            {
                "a": _STR,
                "b": _STR,
                "group": _STR_NULL,
                "group_match": _STR_NULL,
                "groups": {"type": "array", "items": _GROUP},
                "flips": _FLIPS,
            },
        )
    },
}
#: Every item of the arms compared (`items_out`), or one item in full (`item`, with each arm's `artifacts`).
_ITEMS = {
    "type": "object",
    "properties": {
        "items_out": _closed(
            ["dataset_id", "runs", "items"],
            {"dataset_id": _STR, "runs": _STRS, "items": {"type": "array", "items": _ITEM_ROW}},
        ),
        "item": _ONE_ITEM,
        "artifacts": {
            "type": "array",
            "items": shapes.record("an artifact an arm left for the item, with the arm", {"arm": _STR}),
        },
    },
}
#: A dataset's sheet: its rows (each item's text, fields, decisions, labels, signals, pick) and the counts.
_SHEET = {
    "type": "object",
    "required": ["dataset", "metric", "rows"],
    "properties": {
        "dataset": {"type": "string"},
        "metric": {"type": ["string", "null"]},
        "counts": _closed(
            ["wrong", "disagree", "split", "new", "unlabelled", "judge"],
            dict.fromkeys(("wrong", "disagree", "split", "new", "unlabelled", "judge"), _INT),
        ),
        "rows": {
            "type": "array",
            "items": _closed(
                ["item", "text", "fields", "decisions", "labels", "signals", "picked"],
                {
                    "item": _STR,
                    "text": _STR_NULL,
                    "fields": shapes.keyed("per field name, the item's value", True),
                    "decisions": shapes.keyed("per run, the decision shown", True),
                    "labels": shapes.keyed("per label set, its label", True),
                    "signals": shapes.keyed("per signal the item carries, what it says of it", True),
                    "picked": {
                        "type": "string",
                        "description": "the datasets it is picked for; empty when not",
                    },
                },
            ),
        },
        "table": {
            "type": "array",
            "items": shapes.keyed("a row of the printed sheet, column to value", True),
            "description": "the sheet's rows, {column: value}",
        },
        "footer": {
            "type": "array",
            "items": shapes.keyed("a line of the footer, column (line or run) to value", True),
            "description": "per run: its line's values",
        },
    },
}
_RUNS = {
    "type": "string",
    "description": "the arms: arm ids, or system ids (looked up under label), comma-separated",
}
_LABEL = {
    "type": "string",
    "description": 'the label system ids are looked up under: "", silver, repeats, "rescored cd35dc1f", judged/<scorer> (default: the plain arm); `evh run list` shows what is there',
}
_WHERE = {
    "type": "array",
    "items": {"type": "string"},
    "description": "FIELD:VALUE or FIELD:LO..HI, keep only matching items; metric.NAME:VALUE (or LO..HI, LO.., ..HI) keeps the items where ANY arm shown has that value of its per-item metric (a field has one value for every arm, a metric one for each: an item stays when either arm did, e.g. metric.collision:1); an arm's value is the mean over its repeats",
}
_BASELINE = {"type": "string", "description": "the arm the others are compared to (default: the first)"}

OPS = (
    Op("comparison-crosstab", "read", "two per-item scores of an arm crossed (per group, a table of item counts, A's values down, B's across, and the items off the diagonal); or one metric over two arms: the items that flipped between them, each side's k of n over its repeats, a failed call's rows left out and counted",
       "GET", "/compare/crosstab", f"{_I}:comparison_crosstab", f"{_I}:say_crosstab", output=_CROSSTAB, printer=f"{_I}:print_comparison_crosstab",
       inputs={
           "runs": _RUNS,
           "crosstab": {"type": "string", "description": "A,B: two per-item scores of the arms (numbers or true/false); or M, one metric, with exactly two arms in runs (P,C): P's value down, C's across, each the majority of its repeats (more than half, 0/1 scores) over the calls that went through; an item flips when its majority does"},
           "group": {"type": "string", "description": "group by this field of the run's prediction rows (a dotted path, e.g. _meta.gates); default: one group"},
           "group_match": {"type": "string", "description": "with group: the group is the first (...) of the regex found in the field's text, else the whole match; no match: none"},
           "label": _LABEL,
           "where": _WHERE,
           "max_ids": {"type": "integer", "description": "item ids listed per cell (default 8; -1 for all)"},
       }, required=("runs", "crosstab"), public_hidden=("group", "group_match")),
    Op("comparison-items", "read", "every item of the arms compared: each run's whole output and scores beside the reference and the labels; with disagree, only the items the runs decided differently from the first; with item, that one item in full: each arm's output beside the reference, the item itself, its fields and its labels",
       "GET", "/compare/items", f"{_I}:comparison_items", f"{_I}:say_items", output=_ITEMS, printer=f"{_I}:print_comparison_items",
       inputs={
           "runs": _RUNS,
           "item": {"type": "string", "description": "one item's id: that item in full, its text, fields and labels beside each arm's output"},
           "disagree": {"type": "boolean", "description": "only the items the runs decided differently from the first"},
           "baseline": {"type": "string", "description": "the arm the others are compared to: it goes first"},
           "label": _LABEL,
           "metric": {"type": "string", "description": "the measure (default: the metric that decides on the dataset: its goal's measure, else the arms' primary metric)"},
           "where": _WHERE,
           "max_chars": {"type": "integer", "description": "characters of each output the command prints (default 300, 0 = all); the answer keeps them whole"},
       }, required=("runs",), public_dropped="it shows recorded texts: the outputs, the references and the labels"),
    Op("sheet-show", "read", "a dataset's sheet: its items down, a column per run (the first is production's): what it wrote, its scores, the labels, the winner, the signals, and a footer per run",
       "GET", "/datasets/{dataset}/sheet", f"{_I}:sheet_show", f"{_I}:say_sheet", output=_SHEET, printer=f"{_I}:print_sheet_show",
       inputs={
           "runs": _RUNS,
           "metric": {"type": "string", "description": "the measure, or SCORER/METRIC (default: the metric that decides on the dataset: its goal's measure, else the arms' primary metric)"},
           "label": _LABEL,
           "where": _WHERE,
           "by": {"type": "string", "description": "also count the shown rows by this field"},
           "disagree": {"type": "boolean", "description": "only the items where a run decided differently from the first"},
           "split": {"type": "boolean", "description": "only the items the candidates (the runs after the first) decided differently among themselves"},
           "wrong_against": {"type": "string", "description": "only the items where the first run's decision is not this label set's (SET or DATASET/SET)"},
           "new_vs": {"type": "string", "description": "only the items with a field value this dataset has never had"},
           "unlabelled": {"type": "boolean", "description": "only the items no label set labels yet"},
           "judge_disagrees": {"type": "boolean", "description": "only the items where a judge on a validation disagrees with the people's ratings (its term of the validation figure is under chance)"},
           "scores_only": {"type": "boolean", "description": "leave the runs' outputs out, keep their scores"},
       }, required=("runs",), public_dropped="the sheet shows the items' outputs and labels"),
)  # fmt: skip


def _adapter() -> Any:
    """The adapter the views read, set for the helpers of the inspector (catalog_serve) too."""
    from evaluation_harness import catalog_serve as cs  # noqa: PLC0415
    from evaluation_harness.ops.views import _adapter as shared  # noqa: PLC0415

    A = shared()
    if cs.A is not A:
        cs.set_adapter(A)
    return A


def _comparison_crosstab_body(
    runs: str,
    crosstab: str,
    group: str | None = None,
    group_match: str | None = None,
    label: str = "",
    where: list[str] | None = None,
    max_ids: int = 8,
) -> dict[str, Any]:
    from evaluation_harness import _visibility, catalog_views  # noqa: PLC0415
    from evaluation_harness._common import die  # noqa: PLC0415

    if _visibility.public() and group:
        # A recorded field can hold text; the counts of two scores are numbers and ids.
        die("group shows recorded texts: not served publicly", "not-public")
    if group_match and not group:
        die("group_match: with group FIELD", "bad-argument")
    return catalog_views._crosstab(
        _adapter(),
        SimpleNamespace(
            runs=runs,
            crosstab=crosstab,
            group=group,
            group_match=group_match,
            label=label or "",
            where=list(where or []),
            max_ids=max_ids,
        ),
    )


def _comparison_items_body(
    runs: str,
    item: str | None = None,
    disagree: bool = False,
    baseline: str | None = None,
    label: str = "",
    metric: str | None = None,
    where: list[str] | None = None,
    max_chars: int = 300,
) -> dict[str, Any]:
    from evaluation_harness import _visibility, catalog_views  # noqa: PLC0415
    from evaluation_harness._common import die  # noqa: PLC0415

    if _visibility.public():
        die("items shows recorded texts: not served publicly", "not-public")
    if item:
        if disagree or metric or where:
            die("item: one item in full; disagree, metric and where choose among items", "bad-argument")
        return catalog_views.item_view(
            _adapter(), SimpleNamespace(runs=runs, item=item, baseline=baseline, label=label or "")
        )
    return catalog_views._items_out(
        _adapter(),
        SimpleNamespace(
            runs=runs,
            disagree=disagree,
            baseline=baseline,
            label=label or "",
            metric=metric,
            where=list(where or []),
            max_chars=max_chars,
        ),
    )


def _sheet_show_body(dataset: str, runs: str, **given: Any) -> dict[str, Any]:
    from evaluation_harness import catalog_views  # noqa: PLC0415

    args = SimpleNamespace(
        dataset_id=dataset,
        runs=runs,
        metric=given.get("metric"),
        label=given.get("label") or "",
        where=list(given.get("where") or []),
        by=given.get("by"),
        disagree=bool(given.get("disagree")),
        split=bool(given.get("split")),
        wrong_against=given.get("wrong_against"),
        new_vs=given.get("new_vs"),
        unlabelled=bool(given.get("unlabelled")),
        judge_disagrees=bool(given.get("judge_disagrees")),
        scores_only=bool(given.get("scores_only")),
    )
    return catalog_views.sheet_view(_adapter(), args)


comparison_crosstab, print_comparison_crosstab = said.of(_I, "_comparison_crosstab_body")
comparison_items, print_comparison_items = said.of(_I, "_comparison_items_body")
sheet_show, print_sheet_show = said.of(_I, "_sheet_show_body")


def say_crosstab(r: dict[str, Any]) -> str:
    """comparison-crosstab's answer in a line (the command prints the tables, print_comparison_crosstab)."""
    c = r["crosstab"]
    return (
        f"{c['a']} against {c['b']}: {len(c.get('groups') or [])} group(s)"
        if "groups" in c
        else f"{c['a']}: flips"
    )


def say_items(r: dict[str, Any]) -> str:
    """comparison-items' answer in a line (the command prints each item, print_comparison_items)."""
    if "items_out" in r:
        return f"{r['items_out']['dataset_id']}: {len(r['items_out']['items'])} item(s)"
    return f"item {(r.get('item') or {}).get('item_id', '')}"


def say_sheet(r: dict[str, Any]) -> str:
    """sheet-show's answer in a line (the command prints the sheet, print_sheet_show)."""
    return f"{r['dataset']}: {len(r['rows'])} row(s) on {r['metric']}"
