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
    if params.get("mode") == "plain":
        raise RuntimeError("{BIG}{BIG}{BIG} plain " + KEY + " " + "Z" * 1000 + " END-OF-PLAIN")
    if params.get("mode") == "chained":
        try:
            raise ConnectionError("the cause: {BIG} " + KEY + " CAUSE-END")
        except ConnectionError as inner:
            raise RuntimeError("the outer wrapper") from inner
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
    for name in ("down", "bad", "plain", "chained"):
        _runstore.write_text(
            proj,
            f"systems/{name}_v1.yaml",
            f"system_id: {name}_v1\nadapter: adapter.py\nparams:\n  mode: {name}\n  key_file: keys.env\n",
        )
    _runstore.write_text(
        proj,
        "systems/short_v1.yaml",
        "system_id: short_v1\nadapter: adapter.py\nparams:\n  mode: short\n  api_key_env: SHORT_API_KEY\n",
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
        stopped.get("type") == "ProviderKeptFailing" and BIG in msg and 300 < len(msg) <= 4000,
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

    for name in ("plain", "chained"):
        r = evh("run", "create", "--system", f"{name}_v1", "--dataset", "tickets_v1")
        rid = run_id(f"{name}_v1")
        rec = _runstore.read_json(proj, f"runs/{rid}/run.json")
        st = rec.get("stopped") or {}
        chain = " ".join(f"{c.get('type')}: {c.get('message')}" for c in st.get("chain") or [])
        items = rec.get("failed_items") or []
        check(
            f"{name}: a run stopped by a plain exception (no status, no body) is recorded with its type",
            bool(rid) and r.returncode != 0 and st.get("type") == "SystematicFailure",
            (r.returncode, st, (r.stdout + r.stderr)[-300:]),
        )
        if name == "plain":
            check(
                "a 3,000-character message is whole in the record (type and message, in the chain), the key [key]",
                "END-OF-PLAIN" in chain
                and "RuntimeError" in json.dumps(st.get("chain"))
                and KEY not in json.dumps(rec),
                chain[-200:],
            )
            check(
                "... and each failed item keeps its error whole (4,000 at most)",
                bool(items) and all("END-OF-PLAIN" in str(i["error"]) for i in items),
                items[:1],
            )
        else:
            check(
                "an error raised from another keeps the cause's message too, the key [key]",
                "the outer wrapper" in chain
                and "CAUSE-END" in chain
                and "ConnectionError" in chain
                and KEY not in chain,
                chain[-300:],
            )
            check(
                "... and a failed item's error holds its cause",
                bool(items) and all("CAUSE-END" in str(i["error"]) for i in items),
                items[:1],
            )
        shown = evh("run", "show", rid)
        out = shown.stdout + shown.stderr
        marker = "END-OF-PLAIN" if name == "plain" else "CAUSE-END"
        check(
            f"{name}: `evh run show` prints the whole error and the failed items, no key",
            shown.returncode == 0 and marker in out and KEY not in out and "failed item(s)" in out,
            out[-500:],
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
    plain = run_id("plain_v1")
    copied = {n: (dst / "runs" / n / "run.json") for n in (down, bad, plain)}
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
        and s_out.get("type") == "ProviderKeptFailing"
        and s_out.get("status") == 503
        and BIG not in text,
        s_out,
    )
    p_out = (docs.get(plain) or {}).get("stopped") or {}
    check(
        "a hidden dataset's stopped run with a chain keeps type and status only",
        set(p_out) <= {"type", "status", "message"}
        and p_out.get("message") in (None, HIDDEN_WHAT)
        and "END-OF-PLAIN" not in text,
        p_out,
    )
    check(
        "... and a failed item's error is the mark",
        f_out.get("error") == HIDDEN_WHAT and f_out.get("item_id"),
        f_out,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
