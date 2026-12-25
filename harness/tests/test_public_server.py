#!/usr/bin/env python3
"""What a visitor can do to a project, and what another site can do through a person's browser.

    python tests/test_public_server.py        # EVAL_STORE=files (default) or sqlite

- a public server shows nothing of a held-out side's items and records no read of one: a visitor's GET took the item out of
  every score for good;
- a dataset marked `text: hidden` while the server runs stops being answered from what was kept;
- a public read takes an input by the name the API documents (`top`), as this machine's does;
- the inspector on this machine refuses a read a page of another site makes (it would record one too), and answers its own;
- the Workbench's page carries a content security policy, its inline script allowed by hash;
- with every place in the line taken the next request is told to come back.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-public-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-public", EVH_ACTOR="person:tester")
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR", "EVH_PUBLIC"):
    env.pop(k, None)
env.setdefault("EVAL_STORE", "files")
os.environ.clear()
os.environ.update(env)

import _runstore  # noqa: E402
import _serve  # noqa: E402
import _viewer_fixture as fx  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402


def get(port: int, path: str, **headers: str) -> tuple[int, str, dict]:
    hdr = {"Host": f"127.0.0.1:{port}", **{k.replace("_", "-"): v for k, v in headers.items()}}
    try:
        with urllib.request.urlopen(  # nosec B310 - the test's own server
            urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=hdr), timeout=120
        ) as r:
            return r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers)


def reads(ds: str) -> list[str]:
    rel = f"exposure/{ds}.jsonl"
    return _runstore.read_text(proj, rel).splitlines() if _runstore.is_file(proj, rel) else []


def text_of(ds: str, how: str | None) -> None:
    doc = _runstore.read_json(proj, f"datasets/{ds}.json")
    doc.pop("text", None)
    _runstore.write_text(
        proj, f"datasets/{ds}.json", json.dumps({**doc, **({"text": how} if how else {})}, indent=2) + "\n"
    )


try:
    fx.build(proj, env)
    test = f"{fx.DS}_validation"
    for ds in (
        fx.DS,
        test,
    ):  # shown: what is held back below is held back for the seal, not for `text: hidden`
        text_of(ds, None)
    import _cli

    r = _cli.run(proj, env, "dataset", "materialize", test)
    assert r.returncode == 0, (r.stdout + r.stderr)[-500:]
    r = _cli.run(proj, env, "run", "create", "--system", fx.SYSTEMS[0], "--dataset", test)
    assert r.returncode == 0, (r.stdout + r.stderr)[-500:]
    doc = _runstore.read_json(proj, f"datasets/{test}.json")  # held out from here on
    _runstore.write_text(
        proj,
        f"datasets/{test}.json",
        json.dumps({**doc, "sealed": {"at": "2026-12-01T00:00:00Z"}}, indent=2) + "\n",
    )
    held = [i["item_id"] for i in _runstore.read_json(proj, f"datasets/{test}.json")["items"]]
    item = _runstore.read_json(proj, f"datasets/{fx.DS}.json")["items"][0]["item_id"]
    q = urllib.parse.quote
    sealed = f"/api/item?arms={q(f'runs/{test}/{fx.SYSTEMS[0]}')}&item={q(held[0])}&ref={q(f'gold/{test}')}"
    shown = f"/api/item?arms={q(f'runs/{fx.DS}/{fx.SYSTEMS[0]}')}&item={q(item)}"
    before = len(reads(test))

    srv, port, _lines = fx.serve_public(proj, env, "--publish", "outputs,references")
    try:
        code, body, _h = get(port, sealed)
        check(
            "a public server shows nothing of a held-out item",
            code == 200 and fx.MARK not in body,
            (code, body[:300]),
        )
        check(
            "... and records no read of it: it stays in every score", len(reads(test)) == before, reads(test)
        )
        code, body, _h = get(port, shown)
        check(
            "another dataset's published output is shown", code == 200 and fx.MARK in body, (code, body[:300])
        )
        text_of(fx.DS, "hidden")
        late = body
        for _ in range(60):
            code, late, _h = get(port, shown)
            if fx.MARK not in late:
                break
            time.sleep(0.25)
        check(
            "a dataset hidden while the server runs stops being answered from what was kept",
            fx.MARK not in late,
            late[:300],
        )
        text_of(fx.DS, None)
        code, body, _h = get(port, f"/api/v1/goals/{fx.GOAL}/leaderboard?top=1")
        check("a public read takes `top`, as the API documents it", code == 200, (code, body[:300]))
        code, page, hdr = get(port, "/workbench/")
        policy = hdr.get("Content-Security-Policy", "")
        inline = re.findall(r"<script>(.*?)</script>", page, flags=re.S)
        hashes = [base64.b64encode(hashlib.sha256(x.encode()).digest()).decode() for x in inline]
        check("the Workbench has a content security policy that runs its own scripts only",
              code == 200 and "default-src 'none'" in policy and bool(hashes) and all(h in policy for h in hashes)
              and "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0], policy)  # fmt: skip
    finally:
        srv.terminate()
        srv.wait(timeout=10)

    srv, port, _lines = _serve.start(proj, env)
    try:
        for site in ("cross-site", "same-site"):
            code, body, _h = get(port, sealed, Sec_Fetch_Site=site)
            check(
                f"this machine's inspector refuses a {site} page's read of an item",
                code == 403,
                (code, body[:200]),
            )
        check("... and records none", len(reads(test)) == before, reads(test))
        code, body, _h = get(port, sealed, Sec_Fetch_Site="same-origin")
        check(
            "its own page reads the item, and the read is recorded",
            code == 200 and len(reads(test)) == before + 1,
            (code, reads(test)),
        )
    finally:
        srv.terminate()
        srv.wait(timeout=10)

    from evaluation_harness import catalog_serve as cs

    cs.MAX_WAITING = 1
    first, second, refused = cs._computing(), cs._computing(), False
    with first, second:
        waiter = threading.Thread(target=lambda: cs._computing().__enter__(), daemon=True)
        waiter.start()
        for _ in range(100):
            if cs._WAITING[0]:
                break
            time.sleep(0.02)
        try:
            cs._computing().__enter__()
        except cs.Busy:
            refused = True
    check("with every place in the line taken, the next request is told to come back", refused)
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
