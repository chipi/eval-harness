"""Whether text from a dataset may be shown publicly (RFC-019 §4): `text: hidden` on a dataset.

A dataset whose file says `"text": "hidden"` shows no text that comes from it on any public surface:
its items' sources, every arm's outputs on it, its references' texts and per-item labels, judge
reasons, its items' source links, and its text and URL field values. Counts, scores, ids and the
totals of public fields stay. A person's own local views show everything, as before.

Every public surface asks `text_shown(dataset_id, public=...)`: the catalog's pages (always public:
they are what gets published), the inspector and MCP in public mode, `evh dataset items` and
`evh comparison show` under EVH_PUBLIC, and a deployment's copy of the data (_release.py).
"""

from __future__ import annotations

import contextlib
import contextvars
import ipaddress
import json
import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from evaluation_harness import _store
from evaluation_harness.model.datasets import record_file

_CACHE: dict[str, tuple[float, bool | None]] = {}


def hidden(dataset_id: str | None, datasets_dir: Path | None = None, *, closed: bool | None = None) -> bool:
    """True when the dataset's file says `"text": "hidden"`. A dataset whose file is missing or cannot be read says
    nothing: on a public server (`closed`, by default `public()`) it is hidden, as text that cannot be shown to be
    free is not shown; on a person's own machine it is not (nothing of its text is here, or they may see it)."""
    if not dataset_id:
        return False
    shut = public() if closed is None else closed
    f = datasets_dir / f"{dataset_id}.json" if datasets_dir else record_file(dataset_id)
    try:
        mtime = _store.stat(f).st_mtime
    except OSError:
        return shut
    key = str(f)
    if key not in _CACHE or _CACHE[key][0] != mtime:
        try:
            _CACHE[key] = (mtime, json.loads(_store.read_text(f, encoding="utf-8")).get("text") == "hidden")
        except (OSError, ValueError, AttributeError):
            _CACHE[key] = (mtime, None)
    known = _CACHE[key][1]
    return shut if known is None else known


#: Whether the call in progress is a public server's: set per call by `public_call` (the MCP server answers in its own
#: process, so one call's mode cannot be an environment variable another call reads).
_PUBLIC: contextvars.ContextVar[bool] = contextvars.ContextVar("evh_public", default=False)


@contextlib.contextmanager
def public_call(on: bool) -> Iterator[None]:
    """Run the body as a public server's call (or as a local one): what it reads, it reads as that mode says."""
    token = _PUBLIC.set(bool(on))
    try:
        yield
    finally:
        _PUBLIC.reset(token)


def public_env() -> bool:
    """A call made for a public server: inside `public_call(True)`, or in a process started with EVH_PUBLIC set."""
    return _PUBLIC.get() or bool(os.environ.get("EVH_PUBLIC"))


def public() -> bool:
    """Whether this call is a public server's: the server has public hosts (`evh catalog serve --public`), or the call is
    `public_env`. The one answer every reader asks: the hosts and the env were each asked alone, and an in-process public
    call (no hosts) was public to the comparison and not to the inspector's item route."""
    from evaluation_harness.model import compare  # noqa: PLC0415  # compare imports this module

    return bool(compare.LIMITS["hosts"]) or public_env()


def public_profile(p: dict) -> dict:
    """A hidden dataset's profile as a public surface may show it: per item its id and length only;
    the source link, the text, the per-item labels and links gone; the gold's shape (counts) kept."""
    return {
        **{k: v for k, v in p.items() if k not in ("rows", "source")},
        "rows": [
            {
                "item_id": r["item_id"],
                "words": r.get("words"),
                "reference": {},
                # a byte item's length is its size, and its kind (not its hash): what its words are for text (RFC-044 B)
                **({"bytes": r["bytes"], "media_type": r.get("media_type")} if "bytes" in r else {}),
            }
            for r in p.get("rows") or []
        ],
        "text_hidden": True,
    }


def text_shown(dataset_id: str | None, *, public: bool) -> bool:
    """May text derived from this dataset be shown? Always locally; publicly unless it is hidden, cannot be read, or is a
    held-out side: reading an item there takes it out of every score (RFC-031 H1), which a visitor must not be able to
    do, and showing it without a record would hide that it was read."""
    if not public:
        return True
    from evaluation_harness import _exposure  # noqa: PLC0415

    return not (hidden(dataset_id, closed=True) or _exposure.applies(dataset_id))


#: What stands where a hidden dataset's text would be, in a record that says something was there.
HIDDEN_WHAT = "(not published: the dataset's text is hidden)"
#: What a person or an agent wrote about a study's trials, which may quote the items it was shown.
_STUDY_PROSE = ("hypothesis", "rationale", "instruction", "summary")


def study_spec(doc: Any) -> Any:
    """A hidden dataset's study spec: its instructions to an agent (what it was told about the items) and note gone."""
    if not isinstance(doc, dict):
        return doc
    return {k: HIDDEN_WHAT if k in ("directions", "note") else v for k, v in doc.items()}


def study_event(ev: dict) -> dict:
    """A line of a hidden dataset's study log: its prose (hypothesis, rationale, instruction, the summary that quotes them) a mark; the ids, numbers and
    reasons the log decides by stay."""
    return {k: HIDDEN_WHAT if k in _STUDY_PROSE and v else v for k, v in ev.items()}


def faithfulness_record(doc: dict) -> dict:
    """A hidden dataset's faithfulness record: each disagreement keeps its item, kind and commit; what production and
    the replay answered, the error text and the cause a person named are gone."""
    out = {
        **doc,
        "disagreements": [
            {**d, "production": None, "replay": None, **({"error": HIDDEN_WHAT} if d.get("error") else {})}
            for d in doc.get("disagreements") or []
        ],
    }
    if "exceptions" in doc:
        out["exceptions"] = [{**e, "cause": HIDDEN_WHAT} for e in doc["exceptions"] or []]
    return out


def published() -> frozenset[str]:
    """What this server or export publishes on top of the default: `evh catalog serve --publish` (outputs, references,
    prompts), and `catalog: {publish: [prompts]}` in the project's config.yaml (the catalog's export, and a public MCP
    read, which has no flag of its own)."""
    from evaluation_harness import _prompts  # noqa: PLC0415
    from evaluation_harness.model import compare  # noqa: PLC0415

    return frozenset(compare.LIMITS.get("publish") or ()) | (
        frozenset({"prompts"}) if _prompts.published() else frozenset()
    )


def prompt_shown(on: bool | None = None, publish: Iterable[str] | None = None) -> bool:
    """May prompt text be shown? Always on a person's own machine; on a public surface only when it publishes prompts
    (`--publish prompts`, `catalog: {publish: [prompts]}`; owner, 2026-11-23). A system's `params.prompt` is a prompt, as
    a prompt file is. The one answer every reader asks; with no arguments, for the call in progress. The catalog's
    pages pass `on=True`: they are what gets published."""
    shut = public() if on is None else on
    return not shut or "prompts" in (published() if publish is None else publish)


#: What stands where a prompt's text would be.
PROMPT_HIDDEN = "(prompt text: not published here)"


#: What stands where a machine's address, path or key would be.
MACHINE_HIDDEN = "(this machine's: not published here)"
_SECRET_KEY = re.compile(r"(^|[_-])(api_?key|token|secret|password|passwd|credentials?|authorization)$", re.I)
_LOCAL_PATH = re.compile(
    r"(/(Users|home|root|private|tmp|var|opt|mnt|srv|etc|Volumes)/|~/|file:|[A-Za-z]:\\)"
)


def _private_host(host: str) -> bool:
    """A host only this machine or its private network reaches: a bare name, an address of its own, a tailnet's name."""
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host.endswith((".ts.net", ".local", ".internal", ".lan", ".home.arpa"))


def _machines(v: str) -> bool:
    """Whether a value says where this machine keeps things, or how to reach it."""
    if _LOCAL_PATH.match(v):
        return True
    if "://" not in v:
        return False
    try:
        return _private_host(urlsplit(v).hostname or "")
    except ValueError:
        return True


def public_params(v: Any, on: bool | None = None, publish: Iterable[str] | None = None) -> Any:
    """A system's `params` as this surface may show them: `without_prompts`, and on a public surface no key, no path of
    this machine and no address only its network reaches, at any depth (a public address, a provider's, stays)."""
    shown = without_prompts(v, on, publish)
    return _hide_machine(shown) if (public() if on is None else on) else shown


def _hide_machine(v: Any) -> Any:
    if isinstance(v, dict):
        return {
            k: MACHINE_HIDDEN
            if _SECRET_KEY.search(str(k)) and x not in (None, "", {}, [])
            else _hide_machine(x)
            for k, x in v.items()
        }
    if isinstance(v, list):
        return [_hide_machine(x) for x in v]
    return MACHINE_HIDDEN if isinstance(v, str) and _machines(v) else v


def without_prompts(params: Any, on: bool | None = None, publish: Iterable[str] | None = None) -> Any:
    """A system's `params` as this surface may show them: where prompts are not shown, the value of every key whose
    name says prompt (at any depth) is replaced by `PROMPT_HIDDEN`; a text a person wrote into `params.prompt` is not
    told apart from the name of a file."""
    if prompt_shown(on, publish):
        return params
    return _hide_prompts(params)


def _hide_prompts(v: Any) -> Any:
    if isinstance(v, dict):
        return {
            k: (
                PROMPT_HIDDEN
                if "prompt" in str(k).lower() and x not in (None, "", {}, [])
                else _hide_prompts(x)
            )
            for k, x in v.items()
        }
    if isinstance(v, list):
        return [_hide_prompts(x) for x in v]
    return v
