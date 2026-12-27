#!/usr/bin/env python3
"""Byte items (RFC-044 B): $0 and offline.

    python tests/test_byte_items.py

A dataset declares `content: text` (from 0.9.0, `dataset create`'s default) or `content: bytes` (`--content bytes`, for
pictures). In a throwaway project:

- create: a folder of small PNG and JPEG files with `--content bytes` is a dataset whose record says so and whose
  identity is its bytes; a folder with one file that is not UTF-8 is refused for `content: text` (`invalid-file`, the item
  and the offset of its first bad byte) and made with `--content bytes`; a dataset made from a bytes dataset is bytes.
- set: `evh dataset set D --content text` is refused while an item is not UTF-8, and with `bytes` it is recorded as the
  other `dataset set` changes are, with the items and the version unchanged.
- a run: an adapter that takes the item gets exactly the file's bytes, its text is "" (and `score`'s source text); a
  two-argument adapter is refused before any call; the dry run counts bytes; `scorer judge` and `scorer validate` are
  refused for a bytes dataset, naming it.
- a text dataset is refused at run when an item is not UTF-8 (before the first call), and a dataset made before 0.9.0 (no
  `content`) keeps the replacement, says which items it replaced, and its run records how many.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-bytes-"))
SEEN = proj / "seen.jsonl"
os.environ.setdefault("EVAL_STORE", "files")
os.environ.update(
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-byte-items",
    EVH_ACTOR="person:tester",
    EVH_TEST_SEEN=str(SEEN),
    OPENAI_API_KEY="test-not-a-key",
    PYTHONPATH=str(HARNESS) + os.pathsep + os.environ.get("PYTHONPATH", ""),
)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_JUDGE_MAX_COST_USD", "EVH_FOR"):
    os.environ.pop(k, None)

import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format, _items  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

ENV = dict(os.environ)

#: Small files that are not text: a PNG and a JPEG with the signature bytes and a few more, none of them UTF-8.
PNG = (
    bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
        "1f15c4890000000d49444154789c6300010000050001"
    )
    + b"\x00\xff\xfe"
)
JPEG = (
    bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300")
    + bytes(range(128, 160))
    + bytes.fromhex("ffd9")
)
LATIN1 = "ab \xe9 cd".encode("latin-1")  # 0xe9 is not UTF-8: the first bad byte is at offset 3
PICS = {"a.png": PNG, "b.jpg": JPEG, "c.png": PNG + b"\x01", "d.jpeg": JPEG + b"\x02"}

#: An adapter that writes what it was given for each item: its text, its bytes and its media type.
ITEM_ADAPTER = """
import json
import os

from evaluation_harness import adapter as _bundled

PRIMARY_METRIC = _bundled.PRIMARY_METRIC


def call_system(text, params, item):
    with open(os.environ["EVH_TEST_SEEN"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "call", "item": item.item_id, "text": text, "bytes": item.read().hex(),
                            "media_type": item.media_type}) + "\\n")
    return _bundled.Result(output="ok")


def score(output, reference, source_text=None):
    with open(os.environ["EVH_TEST_SEEN"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "score", "source_text": source_text}) + "\\n")
    return {"match": 1.0}
"""
TWO_ADAPTER = """
import json
import os

from evaluation_harness import adapter as _bundled

PRIMARY_METRIC = _bundled.PRIMARY_METRIC


def call_system(text, params):
    with open(os.environ["EVH_TEST_SEEN"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "call-two", "text": text}) + "\\n")
    return _bundled.Result(output="ok")


def score(output, reference):
    return {"match": 1.0}
"""


def evh(*args):
    return _cli.run(proj, ENV, *args, timeout=900)


def out(r):
    return r.stdout + r.stderr


def seen(kind=None):
    rows = [json.loads(ln) for ln in SEEN.read_text(encoding="utf-8").splitlines()] if SEEN.exists() else []
    return [r for r in rows if kind is None or r["kind"].startswith(kind)]


def forget():
    SEEN.unlink(missing_ok=True)


def record(ds):
    return _runstore.read_json(proj, f"datasets/{ds}.json")


def system(name, adapter):
    _runstore.write_text(
        proj,
        f"systems/{name}.yaml",
        f"system_id: {name}\nadapter: {adapter}.py\nparams:\n  provider: echo\n  sentences: 1\n",
    )


def folder(name, files):
    d = proj / name
    d.mkdir(parents=True, exist_ok=True)
    for n, data in files.items():
        (d / n).write_bytes(data)


try:
    # ── the project ──────────────────────────────────────────────────────────────────────────────────────────────
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    folder("pics", PICS)
    folder("words", {f"w{i}.txt": f"item {i}\n".encode() for i in range(3)})
    folder("mixed", {"ok.txt": b"fine\n", "bad.txt": LATIN1})
    (proj / "item.py").write_text(ITEM_ADAPTER, encoding="utf-8")
    (proj / "two.py").write_text(TWO_ADAPTER, encoding="utf-8")
    system("item_v1", "item")
    system("two_v1", "two")

    # ── unit: the reader ─────────────────────────────────────────────────────────────────────────────────────────
    check(
        "first bad byte: the offset of the first byte that is not UTF-8, None for text",
        _items.bad_offset(LATIN1) == 3
        and _items.bad_offset("café".encode()) is None
        and _items.bad_offset(PNG) == 0,
    )

    # ── create ───────────────────────────────────────────────────────────────────────────────────────────────────
    r = evh("dataset", "create", "pics_v1", "--source-dir", "pics", "--content", "bytes")
    check(
        "create --content bytes: a folder of PNG and JPEG files is a dataset",
        r.returncode == 0,
        out(r)[-400:],
    )
    ds = record("pics_v1") if r.returncode == 0 else {}
    check(
        "create --content bytes: the record says `content: bytes`; four items, each identified by its bytes",
        ds.get("content") == "bytes"
        and len(ds.get("items", [])) == 4
        and {i["source_path"]: i["source_sha256"] for i in ds["items"]}
        == {n: __import__("hashlib").sha256(b).hexdigest() for n, b in PICS.items()},
        ds.get("content"),
    )
    r = evh("dataset", "create", "words_v1", "--source-dir", "words")
    ds = record("words_v1") if r.returncode == 0 else {}
    check(
        "create with no --content: `content: text`, the default from 0.9.0",
        r.returncode == 0 and ds.get("content") == "text",
        (out(r)[-300:], ds.get("content")),
    )
    r = evh("dataset", "create", "mixed_v1", "--source-dir", "mixed")
    check(
        "create (text) of a folder with an item that is not UTF-8: refused `invalid-file`, naming the item and the offset "
        "of its first bad byte; no record written",
        r.returncode != 0
        and "invalid-file" in out(r)
        and "bad" in out(r)
        and "offset 3" in out(r)
        and "Traceback" not in out(r)
        and not _runstore.exists(proj, "datasets/mixed_v1.json"),
        out(r)[-400:],
    )
    r = evh("dataset", "create", "mixed_v1", "--source-dir", "mixed", "--content", "bytes")
    check(
        "create --content bytes: the folder with the item that is not UTF-8 is made",
        r.returncode == 0 and record("mixed_v1").get("content") == "bytes",
        out(r)[-300:],
    )
    r = evh("dataset", "create", "pics_text", "--source-dir", "pics", "--content", "text")
    check(
        "create --content text of pictures: refused, as for the default",
        r.returncode != 0
        and "invalid-file" in out(r)
        and not _runstore.exists(proj, "datasets/pics_text.json"),
        out(r)[-300:],
    )
    r = evh("dataset", "create", "pics_v2", "--source-dir", "pics", "--from", "pics_v1")
    check(
        "create --from a bytes dataset, with no --content: the new version is bytes too (inherited, not widened to text)",
        r.returncode == 0 and record("pics_v2").get("content") == "bytes",
        (
            out(r)[-300:],
            record("pics_v2").get("content") if _runstore.exists(proj, "datasets/pics_v2.json") else None,
        ),
    )
    r = evh("dataset", "split", "pics_v1", "--test", "0.5")
    sides = (
        [record(f"pics_v1_{p}").get("content") for p in ("validation", "test")] if r.returncode == 0 else []
    )
    check(
        "a split of a bytes dataset: both sides are bytes",
        sides == ["bytes", "bytes"],
        (out(r)[-300:], sides),
    )
    r = evh("dataset", "create", "pics_v2", "--source-dir", "pics", "--from", "pics_v1", "--force")
    check(
        "create --force over a bytes dataset, with no --content: it keeps what it was (bytes), as it keeps its readers",
        r.returncode == 0 and record("pics_v2").get("content") == "bytes",
        out(r)[-300:],
    )
    folder("more", {"z.png": PNG + b"\x07"})
    steps = (
        ("dataset", "create", "more_v1", "--source-dir", "more", "--content", "bytes"),
        ("dataset", "pick", "more_v1", "--item", "z", "--for", "words_v1"),
        ("dataset", "extend", "words_v1", "--as", "words_ext", "--picks"),
    )
    for argv in steps:
        r = evh(*argv)
        if r.returncode:
            break
    check(
        "extend a dataset of text with a pick from a bytes dataset: the extension is bytes (its items are no longer all text)",
        r.returncode == 0 and record("words_ext").get("content") == "bytes",
        (
            out(r)[-300:],
            record("words_ext").get("content") if _runstore.exists(proj, "datasets/words_ext.json") else None,
        ),
    )
    r = evh("dataset", "show", "pics_v1")
    check(
        "dataset show says the dataset's content",
        r.returncode == 0 and "content" in out(r) and "bytes" in out(r),
        out(r)[-300:],
    )

    # ── set ──────────────────────────────────────────────────────────────────────────────────────────────────────
    r = evh("dataset", "set", "pics_v1", "--content", "text")
    check(
        "set --content text on a dataset whose items are not UTF-8: refused `invalid-file`, naming an item and its offset; "
        "the record is unchanged",
        r.returncode != 0
        and "invalid-file" in out(r)
        and "offset 0" in out(r)
        and record("pics_v1").get("content") == "bytes",
        out(r)[-400:],
    )
    before = record("words_v1")
    r = evh("dataset", "set", "words_v1", "--content", "bytes")
    after = record("words_v1")
    check(
        "set --content bytes: recorded, and said as the other changes are; the items, their hashes and the version stay",
        r.returncode == 0
        and after.get("content") == "bytes"
        and "content text -> bytes" in out(r)
        and after["items"] == before["items"]
        and after["version"] == before["version"],
        out(r)[-300:],
    )
    r = evh("dataset", "set", "words_v1", "--content", "text")
    check(
        "set --content text on a dataset whose items are all UTF-8: allowed",
        r.returncode == 0
        and record("words_v1").get("content") == "text"
        and "content bytes -> text" in out(r),
        out(r)[-300:],
    )
    r = evh("dataset", "set", "words_v1", "--content", "text")
    check(
        "set --content to what it is: nothing written",
        r.returncode == 0 and "nothing written" in out(r),
        out(r)[-200:],
    )
    r = evh("dataset", "set", "words_v1", "--content", "pictures")
    check(
        "set --content with another word: refused",
        r.returncode != 0 and "Traceback" not in out(r),
        out(r)[-200:],
    )

    # ── a run of a bytes dataset ─────────────────────────────────────────────────────────────────────────────────
    r = evh("dataset", "materialize", "pics_v1")
    forget()
    r = r if r.returncode else evh("run", "create", "--system", "item_v1", "--dataset", "pics_v1")
    calls = seen("call")
    got = {c["item"]: c for c in calls}
    want = {n.rsplit(".", 1)[0]: b for n, b in PICS.items()}
    check(
        "run create, an adapter that takes the item: four calls, each given the file's exact bytes (item.read()), "
        "the media type from its suffix, and the text ''",
        r.returncode == 0
        and set(got) == set(want)
        and all(bytes.fromhex(got[i]["bytes"]) == want[i] for i in want)
        and all(c["text"] == "" for c in calls)
        and {i: got[i]["media_type"] for i in got}
        == {"a": "image/png", "b": "image/jpeg", "c": "image/png", "d": "image/jpeg"},
        (out(r)[-300:], [(c["item"], c["text"], c["media_type"]) for c in calls]),
    )
    check(
        "... and score's source text is '' too",
        [s["source_text"] for s in seen("score")] == [""] * 4,
        seen("score"),
    )
    forget()
    runs_before = len(_runstore.listdir(proj, "runs"))
    r = evh("run", "create", "--system", "two_v1", "--dataset", "pics_v1")
    check(
        "run create, a two-argument adapter on a bytes dataset: refused `not-allowed` before any call, saying the items "
        "are bytes and the adapter must take the item; no run written",
        r.returncode != 0
        and "not-allowed" in out(r)
        and "pics_v1's items are bytes: its adapter must take the item" in out(r)
        and not seen("call")
        and len(_runstore.listdir(proj, "runs")) == runs_before
        and "Traceback" not in out(r),
        out(r)[-300:],
    )
    r = evh("run", "create", "--system", "two_v1", "--dataset", "pics_v1", "--dry-run")
    check(
        "... a dry run of it too (it plans the pass)",
        r.returncode != 0 and "its adapter must take the item" in out(r) and not seen("call"),
        out(r)[-300:],
    )
    r = evh("arm", "smoke", "--system", "two_v1", "--dataset", "pics_v1", "--items", "2", "--no-record")
    check(
        "arm smoke, a two-argument adapter on a bytes dataset: refused the same way, no call",
        r.returncode != 0 and "its adapter must take the item" in out(r) and not seen("call"),
        out(r)[-300:],
    )
    r = evh("arm", "smoke", "--system", "item_v1", "--dataset", "pics_v1", "--items", "2", "--no-record")
    calls = seen("call")
    check(
        "arm smoke, an adapter that takes the item: its calls get the bytes and the text ''",
        r.returncode == 0
        and len(calls) == 3
        and all(c["text"] == "" and bytes.fromhex(c["bytes"]) == want[c["item"]] for c in calls),
        (out(r)[-300:], len(calls)),
    )
    r = evh("run", "create", "--system", "item_v1", "--dataset", "pics_v1", "--dry-run")
    total = sum(len(b) for b in PICS.values())
    check(
        "run create --dry-run on a bytes dataset: it counts the items' bytes, not characters",
        r.returncode == 0 and f"{total:,} bytes" in out(r),
        out(r)[-500:],
    )

    # ── scorer judge and scorer validate refuse a bytes dataset ──────────────────────────────────────────────────
    import contextlib
    import io

    import yaml
    from evaluation_harness import _events
    from evaluation_harness import ops as _ops
    from evaluation_harness.model.entity import Problem

    def run_op(name, **inputs):
        buf = io.StringIO()
        code, why = 0, ""
        with _events.to(buf), contextlib.redirect_stdout(buf):
            try:
                code = _ops.OPS[name].run_job(inputs)["exit"]
            except Problem as exc:
                code, why = 1, f"ERROR ({exc.kind}): {exc}"
        return code, buf.getvalue(), why

    import evaluation_harness.judging as judging
    from evaluation_harness import judge_score as js

    judged: list[str] = []

    def never(message, params):
        judged.append(params["model"])
        raise AssertionError("a judge was called on a dataset of bytes")

    judging.call_judge = js.call_judge = never
    (proj / "judge_prompt.txt").write_text(
        'Rate each of the {n} numbered replies on accuracy from 1 to 5. Reply with JSON only: {"accuracy": [...]}\n',
        encoding="utf-8",
    )
    judge = {"provider": "openai", "model": "m-good", "family": "a", "temperature": 0.0, "usd_per_mtok_in": 1.0,
             "usd_per_mtok_out": 1.0, "max_tokens": 400}  # fmt: skip
    _runstore.write_text(
        proj,
        "scorers/rb_v1.yaml",
        yaml.safe_dump({
            "scorer_id": "rb_v1", "kind": "judge", "dataset_id": "pics_v1", "mode": "grade", "explain": False,
            "task": {"source_label": "PICTURE", "output_label": "REPLIES", "dimensions": ["accuracy"], "scale": [1, 5]},
            "prompt": {"file": "judge_prompt.txt"},
            "protocol": {"outputs_per_call": 2, "blinding": True, "order_seed": 0, "position_check_fraction": 0.5,
                         "noise_check_fraction": 0.5},
            "judges": [{"id": "ja", "params": judge},
                       {"id": "jb", "params": {**judge, "provider": "openrouter", "model": "m-bad", "family": "b"}}],
            "cost_cap_usd": 1.0,
        }, sort_keys=False),
    )  # fmt: skip
    code, said, why = run_op("scorer-judge", dataset_id="pics_v1", scorer="rb_v1", unvalidated=True)
    check(
        "scorer judge on a bytes dataset: refused `not-allowed`, naming the dataset; no judge called",
        code != 0 and "not-allowed" in why and "pics_v1" in why and "bytes" in why and not judged,
        why[-300:],
    )
    code, said, why = run_op(
        "scorer-judge", dataset_id="pics_v1", scorer="rb_v1", unvalidated=True, dry_run=True
    )
    check("... its dry run too", code != 0 and "not-allowed" in why and "pics_v1" in why, why[-300:])
    code, said, why = run_op("scorer-validate", scorer="rb_v1", dataset="pics_v1")
    check(
        "scorer validate on a bytes dataset: refused `not-allowed`, naming the dataset; no judge called",
        code != 0 and "not-allowed" in why and "pics_v1" in why and "bytes" in why and not judged,
        why[-300:],
    )

    # ── a text dataset refuses an item that is not UTF-8, at run; a dataset with no `content` replaces and counts ──
    def edit(ds, **keys):
        """The dataset's record as a person edits it: `keys` set, a None one removed."""
        doc = {k: v for k, v in record(ds).items() if k not in keys}
        doc.update({k: v for k, v in keys.items() if v is not None})
        _runstore.write_text(proj, f"datasets/{ds}.json", json.dumps(doc, indent=2) + "\n")

    r = evh("dataset", "materialize", "mixed_v1")
    check(
        "setup: the folder with an item that is not UTF-8, materialized as bytes",
        r.returncode == 0,
        out(r)[-200:],
    )
    edit("mixed_v1", content="text")  # a record that says text of items that are not
    forget()
    runs_before = len(_runstore.listdir(proj, "runs"))
    r = evh("run", "create", "--system", "two_v1", "--dataset", "mixed_v1")
    check(
        "run create on a text dataset with an item that is not UTF-8: refused `invalid-file` before the first call, "
        "naming the item and the offset of its first bad byte; no run written",
        r.returncode != 0
        and "invalid-file" in out(r)
        and "mixed_v1/bad" in out(r)
        and "offset 3" in out(r)
        and not seen("call")
        and len(_runstore.listdir(proj, "runs")) == runs_before
        and "Traceback" not in out(r),
        out(r)[-300:],
    )
    r = evh("arm", "smoke", "--system", "two_v1", "--dataset", "mixed_v1", "--items", "2", "--no-record")
    check(
        "arm smoke on it: refused the same way, before a call",
        r.returncode != 0 and "invalid-file" in out(r) and "offset 3" in out(r) and not seen("call"),
        out(r)[-300:],
    )
    edit("mixed_v1", content=None)  # made before 0.9.0: no `content`
    r = evh("dataset", "set", "mixed_v1", "--content", "text")
    check(
        "dataset set --content text on a dataset with no content and an item that is not UTF-8: refused, record unchanged",
        r.returncode != 0 and "invalid-file" in out(r) and "content" not in record("mixed_v1"),
        out(r)[-300:],
    )
    r = evh("dataset", "pick", "mixed_v1", "--item", "bad", "--for", "words_v1")
    r = evh("dataset", "extend", "words_v1", "--as", "words_bad", "--picks") if r.returncode == 0 else r
    check(
        "extend a text dataset with a pick that is not UTF-8: refused `invalid-file`, and nothing is left behind (no "
        "record, no source folder)",
        r.returncode != 0
        and "invalid-file" in out(r)
        and not _runstore.exists(proj, "datasets/words_bad.json")
        and not (proj / "data" / "sources" / "words_bad").exists(),
        (out(r)[-300:], (proj / "data" / "sources" / "words_bad").exists()),
    )
    forget()
    r = evh("run", "create", "--system", "two_v1", "--dataset", "mixed_v1")
    runs = [n for n in _runstore.listdir(proj, "runs") if n.startswith("two_v1_")]
    rec = _runstore.record_of(proj, runs[-1]) if runs else {}
    texts = {c["text"] for c in seen("call-two")}
    check(
        "run create on a dataset with no `content`: it runs, the item reads with the replacement character, the run says "
        "which item it replaced (a warning), and its record counts them (`items_replaced`: 1)",
        r.returncode == 0
        and "�" in "".join(texts)
        and "WARNING" in out(r)
        and "mixed_v1" in out(r)
        and "bad" in out(r)
        and "--content" in out(r)
        and rec.get("items_replaced") == 1,
        (out(r)[-400:], rec.get("items_replaced")),
    )
    runs_ok = [n for n in _runstore.listdir(proj, "runs") if n.startswith("two_v1_")]
    forget()
    evh("dataset", "materialize", "words_v1")
    r = evh("run", "create", "--system", "two_v1", "--dataset", "words_v1")
    runs_after = [n for n in _runstore.listdir(proj, "runs") if n.startswith("two_v1_") and n not in runs_ok]
    check(
        "a text dataset of valid UTF-8 runs with no warning and records no `items_replaced`",
        r.returncode == 0
        and "WARNING" not in out(r)
        and runs_after
        and "items_replaced" not in _runstore.record_of(proj, runs_after[-1]),
        out(r)[-300:],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
