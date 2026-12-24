"""A field set proposed from a dataset source's features, for a person to read and accept (PLAN_0.8.0 E8).

    evh fieldset propose notes --source croissant --query '{"path": "croissant.json", "text": "text"}'
    evh fieldset propose … --write          write data/fields/<id>.yaml (never over one that exists)

Each feature the source describes (`describe(query)["features"]`, {name: type}) becomes a field: its type mapped to
the field set's (schema.org's sc:Integer is integer, sc:Text text, …); a text feature whose sampled values are few
(at most --max-choices distinct among --sample items) is proposed as a choice, its values listed. The fields that are
the items' text and id are left out (the item and its identity, not fields of it). Nothing is written without --write; the proposal is
checked as `dataset-create` checks a field set, so an accepted one can be used as it is.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

import yaml
from evaluation_harness import _fields, _ids, _sources, _store
from evaluation_harness._common import FIELDS, die, write_text_atomic

#: A source's feature types (schema.org's, Hugging Face's and Python's spellings) as the field set's types.
TYPES = {
    "sc:text": "text", "text": "text", "string": "text", "str": "text", "large_string": "text",
    "sc:integer": "integer", "integer": "integer", "int": "integer", "int32": "integer", "int64": "integer",
    "sc:float": "number", "float": "number", "float32": "number", "float64": "number", "number": "number",
    "sc:boolean": "boolean", "boolean": "boolean", "bool": "boolean",
    "sc:date": "date", "date": "date", "sc:datetime": "datetime", "datetime": "datetime", "timestamp": "datetime",
    "sc:url": "url", "url": "url",
}  # fmt: skip
NAME = re.compile(r"[^a-z0-9_]+")


def propose(
    features: dict[str, str], samples: list[dict[str, Any]], skip: set, max_choices: int
) -> list[dict]:
    """The proposed fields, in the source's order."""
    out = []
    for raw, t in features.items():
        name = NAME.sub("_", str(raw).rsplit("/", 1)[-1].lower()).strip("_")
        if not name or name in skip:
            continue
        kind = TYPES.get(str(t).lower(), "text")
        field: dict[str, Any] = {"name": name, "type": kind}
        seen = [s[name] for s in samples if s.get(name) not in (None, "")]
        values = sorted({str(v) for v in seen})
        if kind in ("date", "datetime") and seen:
            # A source's date type says nothing of its values' shape (a timestamp with no offset is no `datetime`): the
            # type is kept only when every sampled value reads as it, else text, and the description says why.
            from evaluation_harness import _fields  # noqa: PLC0415

            try:
                for v in seen:
                    _fields.parse({"type": kind}, v)
            except (ValueError, TypeError):
                field["type"] = kind = "text"
                t = f"{t}, whose sampled values do not read as a {TYPES.get(str(t).lower())}"
        if kind == "text" and seen and len(values) <= max_choices and len(values) < len(seen):
            field.update(type="choice", values=values)
        field["description"] = f"from the source's {raw} ({t})" + (
            f", {len(values)} values in {len(seen)} sampled" if field["type"] == "choice" else ""
        )
        out.append(field)
    return out


def body(
    *,
    source: str,
    query: str,
    fieldset_id: str,
    sample: int,
    max_choices: int,
    write: bool,
) -> dict[str, Any]:
    """Print (or write) a field set proposed from a source's features."""
    if not _ids.SNAKE.ok(fieldset_id):
        die(
            f"{fieldset_id!r}: {_ids.SNAKE.problem(fieldset_id)} ({_ids.SNAKE.says()})",
            "bad-argument",
        )
    try:
        query_doc = json.loads(query)
    except ValueError as e:
        die(f"--query is not JSON: {e}", "bad-argument")
    # The text is the item, the id its identity and the answer its reference (dataset-create's label set): none is a
    # field of it.
    skip = {query_doc.get("text"), query_doc.get("id"), query_doc.get("answer")} - {None}
    cls, _path = _sources.resolve(source)
    src = cls({})
    try:
        features = (src.describe(query_doc) or {}).get("features") or {}
        samples = []
        if features:
            names = {NAME.sub("_", str(k).rsplit("/", 1)[-1].lower()).strip("_") for k in features}
            keep = sorted(names - skip)
            items = src.items({**query_doc, "fields": keep})
            try:
                for n, it in enumerate(items):
                    if n >= sample:
                        break
                    samples.append(it.get("fields") or {})
            finally:
                # read in part: closed now, not at the interpreter's exit (source_preview says why)
                close = getattr(items, "close", None)
                if close:
                    close()
    except (ValueError, OSError) as e:
        die(f"--source {source}: {e}", "invalid-file")
    if not features:
        die(f"--source {source}: it describes no features to propose fields from", "not-enough")
    fields = propose(features, samples, skip, max_choices)
    doc = {
        "fieldset_id": fieldset_id,
        "description": f"proposed from source {source}; read before accepting",
        "fields": fields,
    }
    problems = _fields.fieldset_problems(fieldset_id, doc)
    if problems:
        die("the proposal is not a valid field set: " + "; ".join(problems[:5]), "invalid-file")
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    # The YAML is the thing to read, so it is part of the answer either way: the terminal shows it, a job's result.json
    # carries it.
    if not write:
        print(
            f"# {len(fields)} field(s). Read it; to accept: the same command with --write",
            file=sys.stderr,
        )
        return {"fieldset": doc, "written": False, "path": None, "n_fields": len(fields), "text": text}
    path = FIELDS / f"{fieldset_id}.yaml"
    if _store.exists(path):
        die(
            f"{path} exists: a field set is not overwritten (name another field set)",
            "would-overwrite",
        )
    _store.mkdir(path.parent, parents=True, exist_ok=True)
    write_text_atomic(path, text)
    return {
        "fieldset": doc,
        "written": True,
        "path": str(path),
        "n_fields": len(fields),
        "text": text,
    }


def say_propose(result: dict[str, Any]) -> str:
    """The proposal's YAML to read before accepting it, or the file it was written to and how to use it."""
    if not result["written"]:
        return result["text"].removesuffix("\n")  # print adds the newline the old `end=""` left to the YAML
    return (
        f"wrote {result['path']}: {result['n_fields']} field(s); use it: "
        f"dataset-create … --fieldset {result['fieldset']['fieldset_id']}"
    )
