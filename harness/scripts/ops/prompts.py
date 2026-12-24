"""The prompt versions' operations (RFC-028, RFC-032 step 3): `evh prompt list`, `evh prompt show`, and the resources
under /api/v1/prompts. A version is recorded by a run, `evh prompt create` or a study; these read them."""

from __future__ import annotations

from typing import Any

from evaluation_harness.ops import shapes
from evaluation_harness.ops.registry import Op

_P = "evaluation_harness.ops.prompts"
_STR = {"type": "string"}
#: A run that used a version, with its primary score.
_RUN = {
    "type": "object",
    "required": ["run_id", "system_id", "dataset_id", "metric", "score"],
    "properties": {
        "run_id": _STR,
        "system_id": {"type": ["string", "null"]},
        "dataset_id": {"type": ["string", "null"]},
        "metric": {"type": ["string", "null"], "description": "the run's primary measure"},
        "score": {"type": ["number", "null"], "description": "its score on that measure"},
    },
}
_PROMPT_LIST = {
    "type": "object",
    "required": ["prompts"],
    "properties": {
        "prompts": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "versions", "latest", "runs"],
                "properties": {
                    "name": {"type": "string", "description": "the prompt's name (segments joined by /)"},
                    "versions": {"type": "integer", "description": "how many versions are recorded"},
                    "latest": {"type": ["string", "null"], "description": "the newest version's id"},
                    "runs": {"type": "integer", "description": "the runs that used any version"},
                },
            },
        }
    },
}
_PROMPT_SHOW = {
    "type": "object",
    "required": ["name", "versions"],
    "properties": {
        "name": _STR,
        "versions": {
            "type": "array",
            "description": "oldest first",
            "items": {
                "type": "object",
                "required": ["id", "name", "sha256", "parent", "note", "created_at", "n", "runs"],
                "properties": {
                    "id": {"type": "string", "description": "<name>/<sha16>"},
                    "name": _STR,
                    "sha256": {"type": "string", "description": "the hash of its bytes"},
                    "parent": {"type": ["string", "null"], "description": "the version it was made from"},
                    "note": {"type": "string", "description": "how it came to be recorded"},
                    "actor": shapes.actor("who recorded it"),
                    "created_at": _STR,
                    "source": shapes.record(
                        "where it was read from: a path and a commit",
                        {"path": _STR, "commit": {"type": ["string", "null"]}},
                        null=True,
                    ),
                    "extension": _STR,
                    "bytes": {"type": "integer"},
                    "n": {"type": "integer", "description": "its number among the name's versions, from 1"},
                    "runs": {"type": "array", "items": _RUN, "description": "the runs that used it"},
                    "text": {
                        "type": "string",
                        "description": "its text, when asked for and the prompts are published here",
                    },
                },
            },
        },
    },
}
_PROMPT_DIFF = {
    "type": "object",
    "required": ["a", "b", "diff", "runs"],
    "properties": {
        "a": _STR,
        "b": _STR,
        "diff": {
            "type": "string",
            "description": "a unified diff of the two texts; empty when they are the same",
        },
        "text_hidden": {
            "type": "boolean",
            "description": "true when the prompts are not published here, and the diff is left out",
        },
        "runs": {
            "type": "object",
            "description": "per version id, the runs that used it",
            "additionalProperties": {"type": "array", "items": _RUN},
        },
    },
}

OPS = (
    Op("prompt-list", "read", "every prompt name: how many versions, the latest, and how many runs used one", "GET",
       "/prompts", f"{_P}:list_prompts", f"{_P}:say_list", output=_PROMPT_LIST),
    Op("prompt-show", "read", "one prompt's versions, oldest first: each one's parent, note, who made it and the runs "
       "that used it", "GET", "/prompts/versions", f"{_P}:show_prompt", f"{_P}:say_prompt", output=_PROMPT_SHOW,
       inputs={
           "name": {"type": "string", "description": "the prompt's name (segments joined by /)"},
           "text": {"type": "boolean", "description": "each version's text too"},
       },
       required=("name",)),
    Op("prompt-diff", "read", "two prompt versions compared: their text as a unified diff, and the runs of each (RFC-028)",
       "GET", "/prompts/diff", f"{_P}:diff_prompts", f"{_P}:say_diff", output=_PROMPT_DIFF,
       inputs={
           "a": {"type": "string", "description": "a version id, <name>/<sha16>"},
           "b": {"type": "string", "description": "the other version id"},
       }, required=("a", "b"), positional=("a", "b")),
)  # fmt: skip


def list_prompts() -> dict[str, Any]:
    """Every prompt name with its versions' count, the latest and the runs that used any."""
    from evaluation_harness import _format, _prompt_cmd, _prompts  # noqa: PLC0415

    _format.require()
    used = _prompt_cmd._runs_of()
    rows = []
    for name in _prompts.names():
        vs = _prompts.versions(name)
        rows.append(
            {
                "name": name,
                "versions": len(vs),
                "latest": vs[-1]["id"] if vs else None,
                "runs": sum(len(used.get((name, v["sha256"]), [])) for v in vs),
            }
        )
    return {"prompts": rows}


def show_prompt(name: str, text: bool = False) -> dict[str, Any]:
    """One prompt's versions, each with the runs that used it; with `text`, each version's text."""
    from evaluation_harness import _format, _prompt_cmd, _prompts, _visibility  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    _format.require()
    vs = _prompts.versions(name)
    if not vs:
        have = _prompts.names()
        raise Problem(
            f"no prompt {name!r}"
            + (f": one of {', '.join(have)}" if have else ": there are no prompt versions"),
            "not-found",
        )
    used = _prompt_cmd._runs_of()
    out = [{**v, "runs": used.get((name, v["sha256"]), [])} for v in vs]
    if (
        text and not _visibility.prompt_shown()
    ):  # a prompt file is a prompt (owner, 2026-11-23): its text only where published
        text = False
    if text:
        for v in out:
            v["text"] = _prompts.text_of(v["id"]).decode("utf-8", "replace")
    return {"name": name, "versions": out}


def say_list(r: dict[str, Any]) -> str:
    """prompt-list's answer as text: one name a line."""
    rows = r["prompts"]
    if not rows:
        return "no prompt versions yet: a run of a system that declares `prompts:` records them"
    w = max(len(x["name"]) for x in rows)
    return "\n".join(
        f"{x['name']:<{w}}  {x['versions']:>3} version(s)  {x['runs']:>4} run(s)  latest {x['latest']}"
        for x in rows
    )


def say_prompt(r: dict[str, Any]) -> str:
    """prompt-show's answer as text: each version, its note and its runs."""
    from evaluation_harness._actor import said  # noqa: PLC0415  # not at the top: _actor loads _common (see datasets)

    lines = []
    for v in r["versions"]:
        who = said(v.get("actor"))
        lines.append(
            f"v{v['n']}  {v['id']}  {v.get('created_at')}  by {who}  parent {v.get('parent') or '-'}"
        )
        lines.append(f"     {v.get('note') or ''}")
        if "text" in v:
            lines.extend(f"     | {x}" for x in str(v["text"]).splitlines())
        lines.extend(f"     run {x['run_id']}  {x['metric']}={x['score']}" for x in v["runs"])
    return "\n".join(lines)


def diff_prompts(a: str, b: str) -> dict[str, Any]:
    """Two versions' text as a unified diff, and the runs that used each."""
    import difflib  # noqa: PLC0415

    from evaluation_harness import _format, _prompt_cmd, _prompts, _visibility  # noqa: PLC0415
    from evaluation_harness.ops.refusing import refusing  # noqa: PLC0415

    _format.require()
    with refusing():
        da, ta = _prompt_cmd._version_or_die(a)
        db, tb = _prompt_cmd._version_or_die(b)
    lines = list(
        difflib.unified_diff(
            ta.decode("utf-8", "replace").splitlines(keepends=True),
            tb.decode("utf-8", "replace").splitlines(keepends=True),
            fromfile=a,
            tofile=b,
        )
    )
    used = _prompt_cmd._runs_of()
    return {
        "a": a,
        "b": b,
        "diff": "".join(lines) if _visibility.prompt_shown() else "",
        **({} if _visibility.prompt_shown() else {"text_hidden": True}),
        "runs": {
            vid: used.get((_prompts.split_id(vid)[0], d.get("sha256", "")), [])
            for vid, d in ((a, da), (b, db))
        },
    }


def say_diff(r: dict[str, Any]) -> str:
    """prompt-diff's answer as text: the diff, then each version's runs."""
    out = [
        r["diff"].rstrip("\n")
        if r["diff"]
        else "the text is not published here (--publish prompts)"
        if r.get("text_hidden")
        else "the two versions are the same text"
    ]
    for vid, runs in r["runs"].items():
        out.append(
            f"\n{vid}: {len(runs)} run(s)"
            + "".join(f"\n  {x['run_id']}  {x['metric']}={x['score']}" for x in runs)
        )
    return "\n".join(out)
