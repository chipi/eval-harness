#!/usr/bin/env python3
"""A stopped run keeps the whole error, never a key, and a release never carries it for a hidden dataset (RFC-044 F): $0, offline.

    python tests/test_stop_error.py

In a throwaway project, with an adapter that raises: one whose provider keeps answering 503 with a long body (the run stops),
one whose call fails on one item with a long message (the item fails, the run goes on). Both quote a (fake) key that the
system's key file holds. The STOPPED line stays short and names `evh run show`; the run's record keeps the error's type, its
whole message, and for an HTTP error its status and body, each up to 4,000 characters, with the key's value `[key]`; a failed
item keeps 4,000 characters, not 300; `evh run show` prints them; and a release of the project with the dataset marked
`text: hidden` carries neither, because a provider may quote the item it was sent.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"
KIT = HERE.parent / "tutorial"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness._visibility import HIDDEN_WHAT  # noqa: E402

KEY = "FAKE-KEY-NOT-A-REAL-KEY-0123456789abcdef"
SHORT = "Zq7!xW"  # six characters: under the key file's floor, but a credential the system itself holds
BIG = "Q" * 600
proj = Path(tempfile.mkdtemp(prefix="evh-stop-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-stop-error", EVAL_MAX_RETRIES="0")
env["SHORT_API_KEY"] = SHORT
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVH_KEY_FILE"):
    env.pop(k, None)

ADAPTER = f"""
import os

from evaluation_harness.adapter import Result

KEY = {KEY!r}


class Http(Exception):
    def __init__(self, message, status, body):
        super().__init__(message)
        self.status_code = status
        self.body = body


def call_system(text, params):
    if params.get("mode") == "down":
        said = {{"error": {{"message": "{BIG} the key " + KEY + " was refused for: " + text[:40]}}}}
        raise Http("Error code: 503 - " + str(said), 503, said)
    if params.get("mode") == "short" and "export" in text:
        raise ValueError("{BIG} the key " + os.environ[params["api_key_env"]] + " was refused for: " + text[:40])
    if params.get("mode") == "bad" and "export" in text:
        raise ValueError("{BIG} parsed " + text[:40] + " with " + KEY)
    return Result(output=text[:40])


def score(output, reference):
    return {{"words": float(len(output.split()))}}
"""


def evh(*args):
    return _cli.run(proj, env, *args, timeout=300)


def git(*args):
    subprocess.run(
        ["git", "-C", str(proj), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        check=True,
        env=env,
    )


def run_id(system_id):
    names = [n for n in _runstore.listdir(proj, "runs") if n.startswith(system_id + "_")]
    return names[-1] if names else ""


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    (proj / "data" / "systems").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    (proj / "adapter.py").write_text(ADAPTER, encoding="utf-8")
    keys = proj / "keys.env"
    keys.write_text(f"FAKE_API_KEY={KEY}\n", encoding="utf-8")
    keys.chmod(0o600)
    for name in ("down", "bad"):
        _runstore.write_text(
            proj,
            f"systems/{name}_v1.yaml",
            f"system_id: {name}_v1\nadapter: adapter.py\nparams:\n  mode: {name}\n  key_file: keys.env\n",
        )
    _runstore.write_text(
        proj,
        "systems/short_v1.yaml",
        f"system_id: short_v1\nadapter: adapter.py\nparams:\n  mode: short\n  api_key_env: SHORT_API_KEY\n",
    )
    r = evh("dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "tickets_v1")
    check("setup: the tutorial dataset", r.returncode == 0, (r.stdout + r.stderr)[-300:])

    r = evh("run", "create", "--system", "down_v1", "--dataset", "tickets_v1")
    out = r.stdout + r.stderr
    down = run_id("down_v1")
    line = next((x for x in out.splitlines() if x.startswith("STOPPED:")), "")
    check("a 503 that outlasts the retries stops the run", r.returncode != 0 and bool(down), out[-400:])
    check(
        "the STOPPED line stays short and ends by naming where the whole error is",
        0 < len(line) < 400 and line.endswith(f"(the whole error: evh run show {down})."),
        line,
    )
    check("the terminal shows no key", KEY not in out, out[-300:])

    rec = _runstore.read_json(proj, f"runs/{down}/run.json")
    stopped = rec.get("stopped") or {}
    msg, body = str(stopped.get("message", "")), str(stopped.get("body", ""))
    check(
        "the run's record says what stopped it: the error's type and its whole message (over 300, up to 4,000 characters)",
        stopped.get("type") == "ServerUnreachable" and BIG in msg and 300 < len(msg) <= 4000,
        (stopped.get("type"), len(msg)),
    )
    check(
        "... and for an HTTP error its status and its body, read from the exception's fields",
        stopped.get("status") == 503 and BIG in body and len(body) <= 4000,
        (stopped.get("status"), body[:80]),
    )
    check(
        "a key the run used is [key] in the record, in the message and the body, and the key is nowhere in the run's files",
        "[key]" in msg
        and "[key]" in body
        and KEY not in json.dumps(rec)
        and not [
            p
            for p in proj.rglob("*")
            if p.is_file() and p.name not in ("keys.env", "adapter.py") and KEY.encode() in p.read_bytes()
        ],
        (msg[-120:], body[-120:]),
    )

    shown = evh("run", "show", down)
    out = shown.stdout + shown.stderr
    check(
        "`evh run show RUN` prints the whole error",
        shown.returncode == 0 and BIG in out and "503" in out and KEY not in out,
        out[-500:],
    )
    as_json = evh("run", "show", down, "--json")
    try:
        got = json.loads(as_json.stdout)["result"]
    except (ValueError, KeyError):
        got = {}
    check(
        "... and `--json` answers the record's `stopped`",
        BIG in str((got.get("stopped") or {}).get("message")),
        as_json.stdout[-300:],
    )

    r = evh("run", "create", "--system", "bad_v1", "--dataset", "tickets_v1")
    bad = run_id("bad_v1")
    items = _runstore.read_json(proj, f"runs/{bad}/run.json").get("failed_items") or []
    err = str(items[0].get("error", "")) if items else ""
    check(
        "a failed item keeps its message to 4,000 characters, not 300, and the key is [key] in it",
        r.returncode == 0 and 300 < len(err) <= 4000 and BIG in err and "[key]" in err and KEY not in err,
        (r.returncode, len(err), (r.stdout + r.stderr)[-300:]),
    )

    r = evh("run", "create", "--system", "short_v1", "--dataset", "tickets_v1")
    short = run_id("short_v1")
    items = _runstore.read_json(proj, f"runs/{short}/run.json").get("failed_items") or []
    err = str(items[0].get("error", "")) if items else ""
    check(
        "a six-character key the system names in `api_key_env` is [key] in a failed item's error, though under the key file's floor",
        bool(short) and BIG in err and "[key]" in err and SHORT not in err,
        (r.returncode, err[-160:], (r.stdout + r.stderr)[-300:]),
    )
    check(
        "... and it is in no file the run wrote",
        bool(short)
        and not [
            str(p.relative_to(proj))
            for p in proj.rglob("*")
            if p.is_file()
            and p.name not in ("keys.env", "adapter.py", "short_v1.yaml")
            and ".git" not in p.parts
            and SHORT.encode() in p.read_bytes()
        ],
    )

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "project")
    doc = _runstore.read_json(proj, "datasets/tickets_v1.json")
    _runstore.write_text(
        proj, "datasets/tickets_v1.json", json.dumps({**doc, "text": "hidden"}, indent=2) + "\n"
    )
    dst = proj / "release" / "data"
    cp = subprocess.run(
        [
            sys.executable,
            str(HERE / "_release.py"),
            "copy-data",
            str(proj / "data"),
            str(dst),
            "--store",
            "files",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=proj,
        check=False,
    )
    copied = {n: (dst / "runs" / n / "run.json") for n in (down, bad)}
    ok = cp.returncode == 0 and all(p.is_file() for p in copied.values())
    docs = {n: json.loads(p.read_text(encoding="utf-8")) for n, p in copied.items()} if ok else {}
    check("setup: the hidden dataset's runs are copied into a release", ok, (cp.stdout + cp.stderr)[-400:])
    text = json.dumps(docs)
    s_out = (docs.get(down) or {}).get("stopped") or {}
    f_out = ((docs.get(bad) or {}).get("failed_items") or [{}])[0]
    check(
        "a release's copy of a hidden dataset's stopped run drops what was quoted: the message and the body are gone, "
        "the type and the status stay",
        s_out.get("message") in (None, HIDDEN_WHAT)
        and "body" not in s_out
        and s_out.get("type") == "ServerUnreachable"
        and s_out.get("status") == 503
        and BIG not in text,
        s_out,
    )
    check(
        "... and a failed item's error is the mark",
        f_out.get("error") == HIDDEN_WHAT and f_out.get("item_id"),
        f_out,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
