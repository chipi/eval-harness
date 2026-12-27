#!/usr/bin/env python3
"""The adapter call takes the item (RFC-044 A): $0 and offline.

    python tests/test_adapter_item.py

In a throwaway project of six tickets (with fields and a tag), project adapters whose `call_system` records what it
was given: one that takes `(text, params, item)`, one `(*args)`, one `(text, params, item=None)` and one of two
arguments. The item is a read-only `Item`: its id and dataset, the materialized file (it exists, and its bytes are
`read()`), a media type from the suffix, fields that cannot be assigned, and its tags. It reaches the adapter through
`run create`, both of `arm smoke`'s calls (the item, then item 1 again for determinism) and a faithfulness replay (the
replay example, its call recorded). A two-argument adapter is called as before, and an adapter that cannot be
inspected gets two.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
KIT = HARNESS / "tutorial"
EXAMPLE = HARNESS.parent / "examples" / "replay-filing"
proj = Path(tempfile.mkdtemp(prefix="evh-adapter-item-"))
SEEN = proj / "seen.jsonl"
os.environ.setdefault("EVAL_STORE", "files")
os.environ.update(
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-adapter-item",
    EVH_ACTOR="person:tester",
    EVH_TEST_SEEN=str(SEEN),
    OPENAI_API_KEY="test-not-a-key",
    PYTHONPATH=str(HARNESS) + os.pathsep + os.environ.get("PYTHONPATH", ""),
)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR"):
    os.environ.pop(k, None)

import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _adapter, _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

ENV = dict(os.environ)

#: What an adapter writes about the item it was given: one JSON line per call.
NOTE = """
import json
import os
from pathlib import Path

from evaluation_harness import adapter as _bundled

PRIMARY_METRIC = _bundled.PRIMARY_METRIC


def note(kind, text, item):
    if item is None:
        row = {"kind": kind, "item": None}
    else:
        try:
            item.fields["x"] = 1
            ro = False
        except TypeError:
            ro = True
        try:
            item.item_id = "other"
            frozen = False
        except AttributeError:
            frozen = True
        p = Path(item.path)
        row = {
            "kind": kind, "item": item.item_id, "dataset": item.dataset_id, "path": str(p), "exists": p.is_file(),
            "same_bytes": p.is_file() and p.read_bytes() == item.read() == text.encode("utf-8"),
            "media_type": item.media_type, "fields": dict(item.fields), "fields_read_only": ro, "frozen": frozen,
            "tags": list(item.tags), "tags_tuple": isinstance(item.tags, tuple),
        }
    with open(os.environ["EVH_TEST_SEEN"], "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\\n")


def score(output, reference):
    return _bundled.score(output, reference)
"""
ADAPTERS = {
    "three": NOTE + "\n\ndef call_system(text, params, item):\n    note('three', text, item)\n    return _bundled.call_system(text, params)\n",
    "star": NOTE + "\n\ndef call_system(*args):\n    note('star', args[0], args[2] if len(args) > 2 else None)\n    return _bundled.call_system(args[0], args[1])\n",
    "dflt": NOTE + "\n\ndef call_system(text, params, item=None):\n    note('dflt', text, item)\n    return _bundled.call_system(text, params)\n",
    "two": NOTE + "\n\ndef call_system(text, params):\n    note('two', text, None)\n    return _bundled.call_system(text, params)\n",
}  # fmt: skip


def evh(*args):
    return _cli.run(proj, ENV, *args, timeout=900)


def out(r):
    return r.stdout + r.stderr


def seen(kind=None):
    """What the adapters wrote, as dicts (those of `kind` when named)."""
    rows = [json.loads(ln) for ln in SEEN.read_text(encoding="utf-8").splitlines()] if SEEN.exists() else []
    return [r for r in rows if kind is None or r["kind"] == kind]


def forget():
    SEEN.unlink(missing_ok=True)


def system(name, adapter):
    _runstore.write_text(
        proj,
        f"systems/{name}.yaml",
        f"system_id: {name}\nadapter: {adapter}.py\nparams:\n  provider: echo\n  sentences: 1\n",
    )


def right(rows, ds, kind, ids):
    """Every call of `kind` carried the item of the dataset it ran on: id, dataset, file, bytes, type, fields, tags."""
    if not rows or any(r["kind"] != kind or r["item"] is None for r in rows):
        return False
    by_id = {i["item_id"]: i for i in ds["items"]}
    return all(
        r["item"] in ids
        and r["dataset"] == ds["dataset_id"]
        and r["exists"]
        and r["same_bytes"]
        and Path(r["path"]).name == (by_id[r["item"]].get("source_path") or r["item"])
        and r["media_type"] == "text/plain"
        and r["fields"] == (by_id[r["item"]].get("fields") or {})
        and r["tags"] == (by_id[r["item"]].get("tags") or [])
        and r["fields_read_only"]
        and r["frozen"]
        and r["tags_tuple"]
        for r in rows
    )


try:
    # ── the unit: the arity test, the media type, the Item ───────────────────────────────────────────────────────
    from evaluation_harness.adapter import Item

    class Opaque:
        """A callable whose signature cannot be read."""

        @property
        def __signature__(self):
            raise ValueError("no signature")

        def __call__(self, text, params, item):
            return None

    def two(text, params): ...
    def three(text, params, item): ...
    def many(*args): ...
    def with_default(text, params, item=None): ...
    def keyword_only(text, params, *, item=None): ...

    check(
        "the arity test: two parameters get two; a third (with or without a default) or *args gets three; a "
        "keyword-only `item` and a callable that cannot be inspected get two",
        not _adapter.call_wants_item(two)
        and _adapter.call_wants_item(three)
        and _adapter.call_wants_item(many)
        and _adapter.call_wants_item(with_default)
        and not _adapter.call_wants_item(keyword_only)
        and not _adapter.call_wants_item(Opaque()),
    )
    types = {
        ".txt": "text/plain", ".json": "application/json", ".md": "text/markdown", ".png": "image/png",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
        ".zzz": "text/plain", "": "text/plain",
    }  # fmt: skip
    check(
        "media_type: from the suffix: the pictures, .txt .json .md, and an unknown or no suffix as text/plain",
        {s: _adapter.media_type_of(Path("x" + s)) for s in types} == types,
        {s: _adapter.media_type_of(Path("x" + s)) for s in types},
    )
    shot = proj / "shot.bin"
    shot.write_bytes(b"\xff\xd8\xff")
    it = Item("i", "d", shot, "image/jpeg", {"a": 1}, ("t",))
    ok = it.read() == b"\xff\xd8\xff" and it.fields["a"] == 1
    try:
        it.fields["b"] = 2  # type: ignore[index]
        ok = False
    except TypeError:
        pass
    try:
        it.item_id = "z"  # type: ignore[misc]
        ok = False
    except AttributeError:
        pass
    check("Item(...): read() is the file's bytes; its fields and its attributes cannot be assigned", ok)
    held = {"a": {"b": 1}, "c": [1]}
    nested = Item("i", "d", shot, "image/jpeg", held, ())
    nested.fields["a"]["b"] = 2  # type: ignore[index]
    nested.fields["c"].append(2)  # type: ignore[attr-defined]
    check(
        "Item(...): an adapter that changes a nested value of `fields` changes its own copy, never what the harness holds",
        held == {"a": {"b": 1}, "c": [1]} and nested.fields["a"]["b"] == 2,
        held,
    )

    # ── the project ──────────────────────────────────────────────────────────────────────────────────────────────
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    shutil.copy(KIT / "ticket_fields.csv", proj / "ticket_fields.csv")
    _runstore.write_bytes(proj, "fields/tickets.yaml", (KIT / "fields" / "tickets.yaml").read_bytes())
    for name, src in ADAPTERS.items():
        (proj / f"{name}.py").write_text(src, encoding="utf-8")
        system(f"{name}_v1", name)
    for argv in (
        ("dataset", "create", "tk_v1", "--source-dir", "tutorial/tickets", "--fieldset", "tickets",
         "--fields", "ticket_fields.csv", "--tag", "support"),
        ("dataset", "materialize", "tk_v1"),
    ):  # fmt: skip
        r = evh(*argv)
        if r.returncode:
            break
    check("setup: six tickets with fields and a tag, materialized", r.returncode == 0, out(r)[-400:])
    ds = _runstore.read_json(proj, "datasets/tk_v1.json")
    ids = {i["item_id"] for i in ds["items"]}
    check(
        "setup: the items carry fields and tags",
        len(ids) == 6 and all(i.get("fields") and i.get("tags") for i in ds["items"]),
        ds["items"][:1],
    )

    # ── run create ───────────────────────────────────────────────────────────────────────────────────────────────
    r = evh("run", "create", "--system", "three_v1", "--dataset", "tk_v1")
    rows = seen("three")
    check(
        "run create, a (text, params, item) adapter: six calls, each with its item: id, dataset, an existing file whose "
        "bytes are read() and the text, text/plain, read-only fields, tuple tags",
        r.returncode == 0
        and len(rows) == 6
        and {x["item"] for x in rows} == ids
        and right(rows, ds, "three", ids),
        (out(r)[-300:], rows[:1]),
    )
    forget()
    r = evh("run", "create", "--system", "star_v1", "--dataset", "tk_v1")
    check(
        "run create, a (*args) adapter: it gets the item as a third argument",
        r.returncode == 0 and len(seen("star")) == 6 and right(seen("star"), ds, "star", ids),
        (out(r)[-300:], seen("star")[:1]),
    )
    forget()
    r = evh("run", "create", "--system", "dflt_v1", "--dataset", "tk_v1")
    check(
        "run create, a (text, params, item=None) adapter: it receives the item (UPGRADING says so)",
        r.returncode == 0 and len(seen("dflt")) == 6 and right(seen("dflt"), ds, "dflt", ids),
        (out(r)[-300:], seen("dflt")[:1]),
    )
    forget()
    r = evh("run", "create", "--system", "two_v1", "--dataset", "tk_v1")
    check(
        "run create, a (text, params) adapter: called as before, six calls, no item and nothing refused",
        r.returncode == 0 and len(seen("two")) == 6 and all(x["item"] is None for x in seen("two")),
        (out(r)[-300:], len(seen("two"))),
    )

    # ── arm smoke: the item's call and item 1's second call ──────────────────────────────────────────────────────
    forget()
    r = evh("arm", "smoke", "--system", "three_v1", "--dataset", "tk_v1", "--items", "3", "--no-record")
    rows = seen("three")
    first = rows[0]["item"] if rows else None
    check(
        "arm smoke, a (text, params, item) adapter: three items and item 1 again for determinism (four calls), each with "
        "its item",
        len(rows) == 4 and right(rows, ds, "three", ids) and [x["item"] for x in rows].count(first) == 2,
        (out(r)[-300:], [x["item"] for x in rows]),
    )
    forget()
    r = evh("arm", "smoke", "--system", "star_v1", "--dataset", "tk_v1", "--items", "2", "--no-record")
    check(
        "arm smoke, a (*args) adapter: both calls get the item",
        len(seen("star")) == 3 and right(seen("star"), ds, "star", ids),
        (out(r)[-300:], len(seen("star"))),
    )
    forget()
    r = evh("arm", "smoke", "--system", "two_v1", "--dataset", "tk_v1", "--items", "2", "--no-record")
    check(
        "arm smoke, a two-argument adapter: three calls as before, no item",
        len(seen("two")) == 3 and all(x["item"] is None for x in seen("two")) and "Traceback" not in out(r),
        (out(r)[-300:], len(seen("two"))),
    )

    # ── the copy an adapter opens, in the database's store: not compared byte for byte on every call ───────────
    from evaluation_harness import _common, _store  # noqa: E402

    mat = _common.MATERIALIZED / "tk_v1"
    rec = ds["items"][0]
    blob = mat / (rec.get("source_path") or rec["item_id"])
    reads: list[str] = []
    real_read = _store.read_bytes

    def counting(p):
        if Path(p) == blob:
            reads.append("blob")
        return real_read(p)

    def maker():
        return _adapter.item_maker(lambda t, p, i: None, "tk_v1", mat)

    sql = _runstore.sqlite()
    shutil.rmtree(proj / ".build" / "items", ignore_errors=True)  # the copies the runs above made
    _store.read_bytes = counting
    try:
        make = maker()
        item = make(rec)
        n_first = len(reads)
        original = item.read()
        base = len(reads)  # (in the files store the item is the blob itself, and reading it is a read)
        make(rec)
        n_cached = len(reads) - base  # the same pass again: verified once
        maker()(rec)
        n_next = len(reads) - base  # the next pass: the copy hashed, the blob not read
        n_same_size = n_size = 0
        healed = healed_size = True
        if sql:
            copy = Path(item.path)
            copy.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))  # same size, one byte changed
            before = len(reads)
            maker()(rec)
            n_same_size, healed = len(reads) - before, copy.read_bytes() == original
            copy.write_bytes(original[:-3])  # another size
            before = len(reads)
            maker()(rec)
            n_size, healed_size = len(reads) - before, copy.read_bytes() == original
    finally:
        _store.read_bytes = real_read
    check(
        "the item's copy (database store): the blob is read once to write it, never again while the copy's size and the "
        "record's `source_sha256` match; a copy changed in place, or cut short, is written again from the blob",
        (n_first, n_cached, n_next) == ((1, 0, 0) if sql else (0, 0, 0))
        and (n_same_size, n_size) == ((1, 1) if sql else (0, 0))
        and healed
        and healed_size,
        (sql, n_first, n_cached, n_next, n_same_size, n_size, healed, healed_size),
    )

    # ── a faithfulness replay: the replay example, its adapter taking the item ───────────────────────────────────
    forget()
    mine = proj / "examples" / "replay-filing"
    shutil.copytree(EXAMPLE, mine, ignore=shutil.ignore_patterns("__pycache__"))
    made = subprocess.run([sys.executable, str(mine / "make_history.py"), "--out", "replay-filing"], cwd=proj,
                          env=ENV, capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8")  # fmt: skip
    adapter_file = mine / "replay_filing.py"
    src = adapter_file.read_text(encoding="utf-8")
    src_cs = "def call_system(text: str, params: dict[str, Any]) -> Result:"
    patched = src.replace(
        src_cs,
        "def call_system(text, params, item):\n    _note(text, item)\n    return _call_system(text, params)\n\n\n"
        "def _call_system(text: str, params: dict[str, Any]) -> Result:",
    ).replace(
        "\ndef warmup(",
        "\n\ndef _note(text, item):\n    import json as _j, os as _o\n    from pathlib import Path as _P\n"
        "    row = {'kind': 'replay', 'item': item.item_id, 'dataset': item.dataset_id, 'path': str(item.path),\n"
        "           'exists': _P(item.path).is_file(), 'same_bytes': _P(item.path).read_bytes() == item.read()"
        " == text.encode('utf-8')}\n"
        "    with open(_o.environ['EVH_TEST_SEEN'], 'a', encoding='utf-8') as f:\n"
        "        f.write(_j.dumps(row) + '\\n')\n\n\ndef warmup(",
        1,
    )
    check(
        "setup: the replay example's adapter takes the item and records it",
        made.returncode == 0 and patched != src and "_note(text, item)" in patched and "def _note" in patched,
        made.stderr[-300:],
    )
    adapter_file.write_text(patched, encoding="utf-8")
    steps: list[tuple[str, ...]] = [
        ("capture", "create", "filing_prod", "--importer", "jsonl", "--query", json.dumps({"path": "replay-filing/rows.jsonl"})),
        ("dataset", "from-capture", "filing_history_v1", "--capture", "filing_prod", "--fieldset", "filing",
         "--field", "ts", "--field", "started", "--field", "production_issue"),
        ("dataset", "materialize", "filing_history_v1"),
        ("run", "create", "--system", "filing_production_v1", "--dataset", "filing_history_v1", "--goal", "filing"),
    ]  # fmt: skip
    r = None
    for step in steps:
        r = evh(*step)
        if r.returncode:
            break
    prod = sorted(n for n in _runstore.listdir(proj, "runs") if n.startswith("filing_production_v1_"))
    check("setup: the replay example's history, captured, and production's recorded run",
          r is not None and r.returncode == 0 and prod, out(r)[-300:])  # fmt: skip
    forget()
    r = evh("faithfulness", "measure", "--system", "filing_replay_v1", "--dataset", "filing_history_v1",
            "--production", prod[-1])  # fmt: skip
    rows = seen("replay")
    fds = _runstore.read_json(proj, "datasets/filing_history_v1.json")
    check(
        "a faithfulness replay: each of the 20 decisions is called with its item (id, dataset, existing file, bytes)",
        r.returncode == 0
        and len(rows) == 20
        and {x["item"] for x in rows} == {i["item_id"] for i in fds["items"]}
        and all(x["dataset"] == "filing_history_v1" and x["exists"] and x["same_bytes"] for x in rows),
        (out(r)[-400:], len(rows)),
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
