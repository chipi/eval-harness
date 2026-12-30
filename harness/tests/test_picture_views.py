#!/usr/bin/env python3
"""Pictures as items, in the views where the items are (RFC-044 B): $0 and offline.

    python tests/test_picture_views.py        # EVAL_STORE=files (default) or sqlite

A bytes dataset of two pictures, a file that is not a picture and a picture over 10 MB, and a hidden copy of the pictures:

- the local catalog server (the inspector) serves a picture from its materialized file with its media type (`/api/picture`),
  and its item view names it (`source.kind: picture`, its url, size and hash); a picture over 10 MB is "picture, 10.0 MB,
  not shown" and is not served; any other byte item is "N bytes";
- a public server answers the picture route `not-public`, and its item view carries no source; `text: hidden` hides a
  dataset's pictures as it hides its text on every public read: `dataset items` under the public flag says "picture, N KB"
  from the profile for a dataset that is shown and, hidden, a length and no hash;
- the command line says "picture, N KB, sha256 …" (`dataset items`, `dataset items --item`, the label sheet's item column),
  and "N bytes" for any other file;
- the inspector's sheet carries the picture in its row;
- a local MCP server answers `dataset-items --item` with an image content block (its media type and bytes) beside the
  text, none for a picture over 10 MB, and a public one answers no image.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-pictures-"))
os.environ.setdefault("EVAL_STORE", "files")
os.environ.update(
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-picture-views",
    EVH_ACTOR="person:tester",
    PYTHONPATH=str(HARNESS) + os.pathsep + os.environ.get("PYTHONPATH", ""),
)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR", "EVH_PUBLIC"):
    os.environ.pop(k, None)

import _cli  # noqa: E402
import _runstore  # noqa: E402
import _serve  # noqa: E402
from evaluation_harness import _format, _items  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

ENV = dict(os.environ)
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
BIN = bytes(range(256)) * 3
BIG = b"\x89PNG" + b"\x00" * (_items.MAX_PICTURE - 3)  # one byte over the limit
SHA = {n: hashlib.sha256(b).hexdigest() for n, b in {"a": PNG, "b": JPEG, "c": BIN, "big": BIG}.items()}


def evh(*args, env=None):
    return _cli.run(proj, env or ENV, *args, timeout=900)


def out(r):
    return r.stdout + r.stderr


def get(port, path, host=None):
    """(status, body bytes, headers) of a GET to the server."""
    try:
        with urllib.request.urlopen(  # nosec B310 - the test's own server
            urllib.request.Request(
                f"http://127.0.0.1:{port}{path}", headers={"Host": host or f"127.0.0.1:{port}"}
            ),
            timeout=120,
        ) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def js(body):
    return json.loads(body.decode("utf-8"))


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    for name, files in (
        ("pics", {"a.png": PNG, "b.jpg": JPEG, "c.bin": BIN, "big.png": BIG}),
        ("hpics", {"a.png": PNG, "b.jpg": JPEG}),
    ):
        (proj / name).mkdir()
        for n, b in files.items():
            (proj / name / n).write_bytes(b)
    steps = (
        ("dataset", "create", "pics_v1", "--source-dir", "pics", "--content", "bytes"),
        ("dataset", "create", "hid_v1", "--source-dir", "hpics", "--content", "bytes"),
        ("dataset", "materialize", "pics_v1"),
        ("dataset", "materialize", "hid_v1"),
        ("dataset", "profile", "pics_v1"),
        ("dataset", "profile", "hid_v1"),
    )
    for argv in steps:
        r = evh(*argv)
        if r.returncode:
            break
    check(
        "setup: a bytes dataset of pictures, a file that is not one and a 10 MB one; a second one, to hide",
        r.returncode == 0,
        out(r)[-400:],
    )
    doc = _runstore.read_json(proj, "datasets/hid_v1.json")
    _runstore.write_text(proj, "datasets/hid_v1.json", json.dumps({**doc, "text": "hidden"}, indent=2) + "\n")

    # ── the command line ─────────────────────────────────────────────────────────────────────────────────────────
    r = evh("dataset", "items", "pics_v1", "--item", "a")
    check(
        "dataset items --item (a picture): 'picture, N KB, sha256 …', never its bytes as text",
        r.returncode == 0
        and f"picture, <1 KB, sha256 {SHA['a'][:12]}" in out(r)
        and "PNG" not in out(r)
        and "�" not in out(r),
        out(r)[-300:],
    )
    r = evh("dataset", "items", "pics_v1", "--item", "c")
    check(
        "dataset items --item (a file that is not a picture): 'N bytes'",
        r.returncode == 0 and f"{len(BIN):,} bytes" in out(r) and "picture" not in out(r).split("\n", 3)[-1],
        out(r)[-300:],
    )
    r = evh("dataset", "items", "pics_v1")
    check(
        "dataset items (the profile): each picture's row says 'picture, N KB, sha256 …', the other file 'N bytes'; the shape says pictures",
        r.returncode == 0
        and f"sha256 {SHA['b'][:12]}" in out(r)
        and f"{len(BIN):,} bytes" in out(r)
        and "10.0 MB" in out(r)
        and "words" not in out(r).split("\n\n", 1)[-1],
        out(r)[-600:],
    )
    r = evh("label", "sheet", "pics_v1", "--out", "sheet.csv")
    cells = (proj / "sheet.csv").read_text(encoding="utf-8-sig") if r.returncode == 0 else ""
    check(
        "label sheet: the item column of a picture says 'picture, N KB, sha256 …' (a CSV holds no picture)",
        r.returncode == 0
        and f"picture, <1 KB, sha256 {SHA['a'][:12]}" in cells
        and f"{len(BIN):,} bytes" in cells
        and "�" not in cells,
        (out(r)[-200:], cells[:300]),
    )

    # ── the local server ─────────────────────────────────────────────────────────────────────────────────────────
    srv, port, _lines = _serve.start(proj, ENV)
    try:
        code, body, hdr = get(port, "/api/picture?dataset=pics_v1&item=a")
        check(
            "local server: /api/picture serves the picture's bytes with its media type (image/png)",
            code == 200 and body == PNG and hdr.get("Content-Type") == "image/png",
            (code, hdr.get("Content-Type"), len(body)),
        )
        code, body, hdr = get(port, "/api/picture?dataset=pics_v1&item=b")
        check(
            "... a JPEG as image/jpeg",
            code == 200 and body == JPEG and hdr.get("Content-Type") == "image/jpeg",
            (code, hdr.get("Content-Type")),
        )
        code, body, hdr = get(port, "/api/picture?dataset=pics_v1&item=c")
        check(
            "... a file that is not a picture is refused (400, bad-argument), not served",
            code == 400 and js(body).get("kind") == "bad-argument" and b"\x00\x01" not in body,
            (code, body[:200]),
        )
        code, body, hdr = get(port, "/api/picture?dataset=pics_v1&item=big")
        check(
            "... a picture over 10 MB is refused: 'picture, 10.0 MB, not shown'",
            code == 409 and "picture, 10.0 MB, not shown" in js(body)["error"],
            (code, body[:200]),
        )
        for q, want in (
            ("dataset=pics_v1&item=nope", 404),
            ("dataset=nope&item=a", 404),
            ("dataset=pics_v1&item=../a", 400),
            ("dataset=../pics_v1&item=a", 400),
            ("dataset=pics_v1", 400),
        ):
            code, body, _h = get(port, f"/api/picture?{q}")
            check(
                f"... {q}: refused ({want}), nothing served",
                code == want and b"PNG" not in body,
                (code, body[:120]),
            )
        code, body, _h = get(port, "/api/item?dataset=pics_v1&item=a")
        src = js(body).get("source", {}) if code == 200 else {}
        check(
            "local inspector's item view: the item is a picture: its media type, size, hash and the url that serves it",
            code == 200
            and src.get("kind") == "picture"
            and src.get("media_type") == "image/png"
            and src.get("bytes") == len(PNG)
            and src.get("sha256") == SHA["a"]
            and src.get("url") == "/api/picture?dataset=pics_v1&item=a"
            and src.get("shown") is True,
            src,
        )
        code, body, _h = get(port, "/api/item?dataset=pics_v1&item=c")
        src = js(body).get("source", {}) if code == 200 else {}
        check(
            "... a file that is not a picture: 'N bytes', no url",
            src.get("kind") == "bytes" and src.get("note") == f"{len(BIN):,} bytes" and "url" not in src,
            src,
        )
        code, body, _h = get(port, "/api/item?dataset=pics_v1&item=big")
        src = js(body).get("source", {}) if code == 200 else {}
        check(
            "... a picture over 10 MB: 'picture, 10.0 MB, not shown', no url",
            src.get("kind") == "picture"
            and src.get("shown") is False
            and src.get("note") == "picture, 10.0 MB, not shown"
            and "url" not in src,
            src,
        )
        code, body, _h = get(port, "/api/sheet?dataset=pics_v1")
        rows = {r["item"]: r for r in js(body).get("rows", [])} if code == 200 else {}
        check(
            "the inspector's sheet: a picture's row carries its url and says 'picture, N KB, sha256 …'; the other file's row has "
            "no url; the picture over 10 MB has none either",
            rows.get("a", {}).get("picture") == "/api/picture?dataset=pics_v1&item=a"
            and rows["a"]["text"].startswith("picture, <1 KB, sha256 ")
            and not rows.get("c", {}).get("picture")
            and not rows.get("big", {}).get("picture")
            and rows.get("c", {}).get("text") == f"{len(BIN):,} bytes",
            {k: (v.get("picture"), v.get("text")) for k, v in rows.items()},
        )
    finally:
        _serve.stop(srv, proj)

    # ── a public server ──────────────────────────────────────────────────────────────────────────────────────────
    srv, port, _lines = _serve.start(proj, ENV, "--public", "example.org")
    try:
        for ds in ("pics_v1", "hid_v1"):
            code, body, _h = get(port, f"/api/picture?dataset={ds}&item=a", host="example.org")
            check(
                f"public server: /api/picture on {ds} answers not-public (403), serves nothing",
                code == 403 and js(body).get("kind") == "not-public" and PNG not in body,
                (code, body[:200]),
            )
        code, body, _h = get(port, "/api/item?dataset=pics_v1&item=a", host="example.org")
        check(
            "public server: the item view of a bytes dataset carries no source (the item is not served publicly)",
            "source" not in (js(body) if code == 200 else {})
            and PNG not in body
            and b"picture" not in body.lower().replace(b"pictures", b""),
            (code, body[:200]),
        )
    finally:
        _serve.stop(srv, proj)

    # ── `text: hidden` hides a dataset's pictures as its text ────────────────────────────────────────────────────
    pub = dict(ENV, EVH_PUBLIC="1")
    r = evh("dataset", "items", "pics_v1", env=pub)
    check(
        "public read of a shown bytes dataset: each picture is 'picture, N KB, sha256 …' from the profile, never the picture",
        r.returncode == 0 and f"picture, <1 KB, sha256 {SHA['a'][:12]}" in out(r),
        out(r)[-400:],
    )
    r = evh("dataset", "items", "hid_v1", env=pub)
    check(
        "public read of a hidden bytes dataset: an id and a size per item (as its words are), no hash",
        r.returncode == 0
        and "sha256" not in out(r)
        and SHA["a"][:12] not in out(r)
        and SHA["b"][:12] not in out(r)
        and "picture, <1 KB" in out(r),
        out(r)[-400:],
    )
    r = evh("dataset", "items", "hid_v1", "--item", "a", env=pub)
    check(
        "public read of one item of a hidden bytes dataset: refused, as its text is (not-public)",
        r.returncode != 0 and "not-public" in out(r),
        out(r)[-300:],
    )

    # ── the public site: the dataset's page says what each item is from the profile, and holds no picture ────────
    (proj / "item.py").write_text(
        "from evaluation_harness import adapter as _b\n\nPRIMARY_METRIC = _b.PRIMARY_METRIC\n\n\n"
        "def call_system(text, params, item):\n    return _b.Result(output=str(len(item.read())))\n\n\n"
        "def score(output, reference):\n    return {'match': 1.0}\n",
        encoding="utf-8",
    )
    for sid in ("item_v1", "item_v2"):
        _runstore.write_text(
            proj, f"systems/{sid}.yaml", f"system_id: {sid}\nadapter: item.py\nparams:\n  provider: echo\n"
        )
    for ds in ("pics_v1", "hid_v1"):
        for sid in ("item_v1", "item_v2"):
            r = evh("run", "create", "--system", sid, "--dataset", ds)
    r = evh("catalog", "build", "--out", "cat")
    pages = (
        {p.name: p.read_text(encoding="utf-8") for p in (proj / "cat").rglob("*.html")}
        if r.returncode == 0
        else {}
    )
    page = next((t for n, t in pages.items() if n.startswith("pics_v1")), "")
    hidden_page = next((t for n, t in pages.items() if n.startswith("hid_v1")), "")
    check(
        "catalog build: a shown bytes dataset's page says 'picture, N KB, sha256 …' per picture and 'N bytes' for the other "
        "file, from the profile",
        r.returncode == 0
        and f"picture, &lt;1 KB, sha256 {SHA['a'][:12]}" in page
        and f"{len(BIN):,} bytes" in page,
        (out(r)[-200:], sorted(pages)[:12]),
    )
    check(
        "... a hidden one's page says the size and no hash",
        hidden_page != ""
        and SHA["a"][:12] not in hidden_page
        and "sha256" not in hidden_page.split("<main", 1)[-1],
        hidden_page[:200],
    )
    check(
        "... no page of the site holds a picture's bytes or links to the picture route",
        not any("/api/picture" in t or "PNG" in t for t in pages.values()),
    )

    # ── a local MCP server: an image content block ───────────────────────────────────────────────────────────────
    import asyncio

    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    cli = HARNESS / "scripts" / "cli.py"

    async def ask(extra, item):
        params = StdioServerParameters(
            command=sys.executable, args=[str(cli), "mcp", "serve", *extra], cwd=str(proj), env=ENV
        )
        async with stdio_client(params) as (rd, wr), ClientSession(rd, wr) as s:
            await s.initialize()
            return await s.call_tool("dataset-items", {"dataset": "pics_v1", "item": item})

    res = asyncio.run(ask([], "a"))
    images = [c for c in res.content if c.type == "image"]
    texts = [c for c in res.content if c.type == "text"]
    check(
        "local MCP server: dataset-items --item on a picture answers its text block and an image block (its media type, its bytes)",
        not res.is_error
        and len(images) == 1
        and images[0].mime_type == "image/png"
        and base64.b64decode(images[0].data) == PNG
        and texts
        and "image/png" in texts[0].text,
        [c.type for c in res.content],
    )
    res = asyncio.run(ask([], "big"))
    check(
        "... a picture over 10 MB: no image block",
        not res.is_error and not [c for c in res.content if c.type == "image"],
        [c.type for c in res.content],
    )
    res = asyncio.run(ask([], "c"))
    check(
        "... a file that is not a picture: no image block",
        not res.is_error and not [c for c in res.content if c.type == "image"],
        [c.type for c in res.content],
    )
    res = asyncio.run(ask(["--public"], "a"))
    check(
        "a public MCP server: no image block (and the item input is refused, as for text)",
        not [c for c in res.content if c.type == "image"],
        [c.type for c in res.content],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
