#!/usr/bin/env python3
"""Prompt versions, and the code a system runs (RFC-028), $0 and offline.

    python tests/test_prompts.py

A config declares a prompt file and a prompt root; a run records each version once, gives the adapter the text and a
per-run copy of the root (removed after), and records the hashes under the fingerprint's settings. Editing the file
makes a second version; the same bytes reuse one; two arms that differ only in a prompt differ only in
`settings.prompts`; a config with no prompts keeps its fingerprint; eight runs recording the same new bytes make one
version; the run after a recorded version is not dirty. `code:` records a checkout's commit and changed files, its
path outside the hash. The commands list, diff, record and export versions; V24 catches a changed snapshot.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
KIT = HERE.parent / "tutorial"
from evaluation_harness import _fingerprint  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _runstore  # noqa: E402
import _runview  # noqa: E402
from evaluation_harness import _format  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-prompts-"))
env = dict(os.environ, EVH_ACTOR="person:test", EVAL_HOME=str(proj), EVAL_BUILD_REF="test-prompts")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVH_FOR"):
    env.pop(k, None)

# An adapter that answers with what it was given: the prompt's text and a file from the root's copy.
ECHO = """from pathlib import Path
from evaluation_harness.adapter import Result, score  # noqa: F401
def call_system(text, params):
    p = (params.get("prompts") or {}).get("summary/user") or {}
    root = params.get("prompt_root")
    side = Path(root, "sub", "b.txt").read_text().strip() if root else ""
    Path(".build").mkdir(exist_ok=True)
    Path(".build/seen_root.txt").write_text(str(root))
    out = p.get("text", "").strip() + " | " + side + " | " + text.split(".")[0] + "."
    Path(".build/seen_output.txt").write_text(out)
    return Result(output=out, cost_usd=0.0)
"""


import _cli  # noqa: E402


def evh(*args):
    return _cli.run(proj, env, *args)


def system(name, cid, extra=""):
    _runstore.write_text(
        proj,
        f"systems/{cid}.yaml",
        f"system_id: {cid}\nadapter: echo.py\n{extra}params:\n  provider: echo\n",
    )
    return cid


def metrics_of(prefix):
    out = []
    for n in _runstore.listdir(proj, "runs"):
        if n.startswith(prefix):
            out.append(_runview.record_of(proj, n)[1])
    return sorted(out, key=lambda m: m["run_id"])


def git(path, *args):
    return subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True, check=False, encoding="utf-8"
    )


try:
    (proj / "data" / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    shutil.copytree(KIT / "tickets", proj / "tickets")
    (proj / "echo.py").write_text(ECHO, encoding="utf-8")
    (proj / "prompts").mkdir()
    (proj / "prompts" / "user.txt").write_text("Summarise in one line.\n", encoding="utf-8")
    root = proj / "lib_prompts"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_text("unvaried\n", encoding="utf-8")
    (root / "sub" / "b.txt").write_text("system v1\n", encoding="utf-8")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (proj / ".gitignore").write_text(".build/\n", encoding="utf-8")
    r = evh("dataset", "create", "--dataset-id", "tk_v1", "--source-dir", "tickets")
    r = r if r.returncode else evh("dataset", "materialize", "--dataset-id", "tk_v1")
    check("setup: a dataset and an adapter that answers with its prompts", r.returncode == 0, r.stderr[-300:])

    declared = (
        "prompts:\n  summary/user: {file: prompts/user.txt}\n"
        "prompt_root:\n  name: lib\n  path: lib_prompts\n  vary: [sub/b.txt]\n"
    )
    c1 = system("p1", "p1_v1", declared)
    # The project committed as a person would before running: data/ tracked, so its new parts show one by one.
    git(proj, "init", "-q")
    git(proj, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    git(proj, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    r = evh("run", "create", "--system", c1, "--dataset", "tk_v1")
    m = metrics_of("p1_v1")
    fp = (m[-1].get("fingerprint") or {}) if m else {}
    s = fp.get("settings") or {}
    seen_out = proj / ".build" / "seen_output.txt"
    out_rows = seen_out.read_text(encoding="utf-8") if seen_out.exists() else ""
    seen = proj / ".build" / "seen_root.txt"
    seen_root = seen.read_text(encoding="utf-8") if seen.exists() else ""
    check(
        "a run records each declared prompt, gives the adapter the text and a copy of the root, removed after",
        r.returncode == 0
        and set(s.get("prompts") or {}) == {"summary/user", "lib/sub/b.txt"}
        and bool(s.get("prompt_root_sha256"))
        and "Summarise in one line. | system v1 |" in out_rows
        and ".build/prompt-roots/" in seen_root
        and not Path(seen_root).exists(),
        (r.returncode, r.stderr[-300:], s, out_rows[:200], seen_root),
    )
    v = evh("prompt", "list", "--json")
    rows = (json.loads(v.stdout).get("result") or {}).get("prompts", []) if v.returncode == 0 else []
    check(
        "evh prompt list: both names, one version each, the run that used them",
        sorted((x["name"], x["versions"], x["runs"]) for x in rows)
        == [("lib/sub/b.txt", 1, 1), ("summary/user", 1, 1)],
        (v.stdout[-300:], v.stderr[-300:]),
    )
    if not _runstore.sqlite():  # in SQLite every run changes the tracked database, prompts or not (RFC-025)
        status = git(proj, "status", "--porcelain").stdout
        check(
            "recording versions leaves the tree clean (data/prompts/ ignored as run output is)",
            "data/prompts/" in status and not _fingerprint.filter_dirt(status, "data/"),
            status,
        )

    # The same bytes reuse the version; an edit is a new one; the two runs differ only in that prompt.
    r = evh("run", "create", "--system", c1, "--dataset", "tk_v1")
    (proj / "prompts" / "user.txt").write_text("Summarise in one short line.\n", encoding="utf-8")
    r2 = evh("run", "create", "--system", c1, "--dataset", "tk_v1")
    m = metrics_of("p1_v1")
    vers = evh("prompt", "show", "--name", "summary/user", "--json")
    vs = (json.loads(vers.stdout).get("result") or {}).get("versions", []) if vers.returncode == 0 else []
    f1, f3 = (m[0].get("fingerprint") or {}), (m[-1].get("fingerprint") or {})
    parts_moved = [p for p in _fingerprint.PARTS if f1.get(f"{p}_sha256") != f3.get(f"{p}_sha256")]
    check(
        "the same bytes reuse a version; an edit makes the second; only the settings' hash moves",
        r.returncode == 0 and r2.returncode == 0 and len(vs) == 2 and parts_moved == ["settings"]
        and f1["settings"]["prompts"]["lib/sub/b.txt"] == f3["settings"]["prompts"]["lib/sub/b.txt"],
        (len(vs), parts_moved),
    )  # fmt: skip
    d = evh("prompt", "diff", vs[0]["id"] if vs else "x", vs[-1]["id"] if vs else "y")
    check(
        "prompt-diff: the change as a unified diff, and each version's runs",
        d.returncode == 0
        and "-Summarise in one line." in d.stdout
        and "+Summarise in one short line." in d.stdout,
        d.stdout[-400:] + d.stderr[-200:],
    )

    # A config with no prompts keeps its fingerprint as it was (no new key).
    plain = system("plain", "plain_v1")
    r = evh("run", "create", "--system", plain, "--dataset", "tk_v1")
    pm = metrics_of("plain_v1")
    check(
        "a config with no prompts and no code: neither key in its fingerprint",
        r.returncode == 0 and pm and "prompts" not in pm[-1]["fingerprint"]["settings"]
        and "code" not in pm[-1]["fingerprint"]["deployment"],
        r.stderr[-200:],
    )  # fmt: skip

    # Eight runs recording the same new bytes at once: one version.
    (proj / "prompts" / "user.txt").write_text("A third wording.\n", encoding="utf-8")
    with ThreadPoolExecutor(8) as ex:
        codes = list(
            ex.map(lambda _: evh("run", "create", "--system", c1, "--dataset", "tk_v1").returncode, range(8))
        )
    vers = evh("prompt", "show", "--name", "summary/user", "--json")
    vs = (json.loads(vers.stdout).get("result") or {}).get("versions", []) if vers.returncode == 0 else []
    check(
        "eight runs at once on new bytes: all succeed, one version recorded",
        codes == [0] * 8 and len(vs) == 3,
        (codes, len(vs)),
    )

    # code: a checkout's commit and changed files; its path is provenance.
    sysrepo = proj / "system"
    sysrepo.mkdir()
    (sysrepo / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(sysrepo, "init", "-q")
    git(sysrepo, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    git(sysrepo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
    c2 = system("code", "code_v1", "code: {path: system}\n")
    r = evh("run", "create", "--system", c2, "--dataset", "tk_v1")
    (sysrepo / "app.py").write_text("x = 2\n", encoding="utf-8")
    r2 = evh("run", "create", "--system", c2, "--dataset", "tk_v1")
    git(sysrepo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "two")
    r3 = evh("run", "create", "--system", c2, "--dataset", "tk_v1")
    cm = metrics_of("code_v1")
    codes3 = [(x["fingerprint"]["deployment"].get("code") or {}) for x in cm]
    check(
        "code: the commit and changed files recorded; a new commit moves deployment.code.commit",
        r.returncode == r2.returncode == r3.returncode == 0 and len(codes3) == 3
        and codes3[0]["dirty"] == [] and codes3[1]["dirty"] == ["app.py"]
        and codes3[0]["commit"] == codes3[1]["commit"] != codes3[2]["commit"],
        codes3,
    )  # fmt: skip
    same = dict(cm[-1]["fingerprint"])
    moved = json.loads(json.dumps(same))
    moved["deployment"]["code"]["path"] = "/elsewhere/system"
    check(
        "the checkout's path is outside the hash: two clones of one commit are one system",
        _fingerprint.seal(json.loads(json.dumps(same)))["deployment_sha256"]
        == _fingerprint.seal(moved)["deployment_sha256"],
    )

    # prompt-version with a parent; export; V24.
    vid = vs[-1]["id"] if vs else "x"
    pv = evh(
        "prompt",
        "create",
        "--name",
        "summary/user",
        "--text",
        "A fourth wording.\n",
        "--parent",
        vid,
        "--note",
        "shorter",
    )
    vers = evh("prompt", "show", "--name", "summary/user", "--json")
    vs = (json.loads(vers.stdout).get("result") or {}).get("versions", []) if vers.returncode == 0 else []
    check(
        "prompt-version records a version with its parent and note; the same bytes again are named, not doubled",
        pv.returncode == 0 and len(vs) == 4 and vs[-1]["parent"] == vid and vs[-1]["note"] == "shorter"
        and "already recorded" in evh("prompt", "create", "--name", "summary/user", "--text", "A fourth wording.\n", "--note", "x").stdout,
        (pv.stdout[-300:], pv.stderr[-300:]),
    )  # fmt: skip
    ex = evh("prompt", "export", "--id", vs[-1]["id"] if vs else "x", "--to", "exported.txt")
    bad = evh("prompt", "export", "--id", vid, "--to", str(proj / "venv/lib/site-packages/p.txt"))
    check(
        "prompt-export writes the bytes; a path inside an installed package is refused",
        ex.returncode == 0 and (proj / "exported.txt").read_text(encoding="utf-8") == "A fourth wording.\n"
        and bad.returncode != 0 and "installed package" in bad.stderr,
        (ex.stderr[-200:], bad.stderr[-200:]),
    )  # fmt: skip
    # The catalog's prompts page: names and versions always; the text only when the project publishes it.
    r = evh("catalog", "build")
    page = (
        (proj / ".build" / "catalog" / "prompts.html").read_text(encoding="utf-8")
        if r.returncode == 0
        else ""
    )
    (proj / "config.yaml").write_text("catalog: {publish: [prompts]}\n", encoding="utf-8")
    r2 = evh("catalog", "build")
    page2 = (
        (proj / ".build" / "catalog" / "prompts.html").read_text(encoding="utf-8")
        if r2.returncode == 0
        else ""
    )
    (proj / "config.yaml").unlink()
    check(
        "the prompts page: names and versions; the text and diffs only with catalog: {publish: [prompts]}",
        "summary/user" in page and "lib/sub/b.txt" in page and "A third wording" not in page
        and "A third wording" in page2 and "the change from v1" in page2,
        (r.stderr[-200:], r2.stderr[-200:]),
    )  # fmt: skip
    ok = evh("check")
    name, sha16 = vs[0]["id"].rsplit("/", 1) if vs else ("x", "y")
    _runstore.write_text(proj, f"prompts/{name}/{sha16}.txt", "tampered\n")
    tampered = evh("check")
    check(
        "V24: passes on recorded versions, fails on a changed snapshot",
        "ok   V24" in ok.stdout and "FAIL V24" in tampered.stdout and "do not hash" in tampered.stdout,
        (next((x for x in ok.stdout.splitlines() if "V24" in x), ""), tampered.stdout[-500:]),
    )

    # RFC-032 step 4b: a run records the prompt its adapter sent, by the adapter's prompts(params), only when its
    # fingerprint declares that prompt's hash; outside the fingerprint's hash.
    hooked = """import hashlib
from evaluation_harness.adapter import Result, score  # noqa: F401
TEXT = "Say it in one line."
def call_system(text, params):
    return Result(output=text.split(".")[0] + ".", cost_usd=0.0)
def fingerprint(params):
    return {"prompt_sha256": hashlib.sha256(SENT.encode()).hexdigest()}
def prompts(params):
    return {"tickets/line": TEXT}
"""
    (proj / "hooked.py").write_text(hooked.replace("SENT", "TEXT"), encoding="utf-8")
    (proj / "wrong.py").write_text(hooked.replace("SENT", '"another text"'), encoding="utf-8")
    for cid, adapter in (("hooked_v1", "hooked.py"), ("wrong_v1", "wrong.py")):
        _runstore.write_text(
            proj, f"systems/{cid}.yaml", f"system_id: {cid}\nadapter: {adapter}\nparams:\n  provider: echo\n"
        )
    runs4b = [evh("run", "create", "--system", "hooked_v1", "--dataset", "tk_v1", "--json") for _ in range(2)]
    ids = [
        json.loads(r.stdout)["result"]["values"]["runs"][0]["run_id"] if r.returncode == 0 else None
        for r in runs4b
    ]
    recs = [_runview.record_of(proj, i)[1] if i else {} for i in ids]
    vids = [(m.get("prompt_versions") or {}).get("tickets/line") for m in recs]
    import hashlib

    sha = hashlib.sha256(b"Say it in one line.").hexdigest()
    check(
        "4b: a run records the prompt its adapter sent, as a version of its name; a second run reuses it",
        all(r.returncode == 0 for r in runs4b)
        and vids == [f"tickets/line/{sha[:16]}"] * 2
        and _runstore.read_text(proj, f"prompts/tickets/line/{sha[:16]}.txt") == "Say it in one line."
        and len(_runstore.listdir(proj, "prompts/tickets/line")) == 2,
        ([(r.returncode, r.stdout[:300], r.stderr[-200:]) for r in runs4b], vids),
    )
    check(
        "4b: the version stays outside the fingerprint (its hash is the same with or without it)",
        all("prompt_versions" not in json.dumps(m.get("fingerprint")) for m in recs)
        and len({m["fingerprint"]["hash"] for m in recs}) == 1,
        [m.get("fingerprint", {}).get("hash") for m in recs],
    )
    wrong = evh("run", "create", "--system", "wrong_v1", "--dataset", "tk_v1", "--json")
    wid = json.loads(wrong.stdout)["result"]["values"]["runs"][0]["run_id"] if wrong.returncode == 0 else None
    scratch = evh("run", "create", "--system", "hooked_v1", "--dataset", "tk_v1", "--scratch")
    check(
        "4b: a text that is not the prompt the fingerprint declares is not recorded, and says so; nor a scratch pass",
        wid is not None
        and "prompt_versions" not in _runview.record_of(proj, wid)[1]
        and "not the prompt the fingerprint declares" in (wrong.stdout + wrong.stderr)
        and scratch.returncode == 0
        and len(_runstore.listdir(proj, "prompts/tickets/line")) == 2,
        (wrong.stdout[-300:], scratch.stderr[-300:]),
    )
    shown = evh("prompt", "show", "--name", "tickets/line", "--json")
    runs_shown = (json.loads(shown.stdout)["result"]["versions"][0]["runs"]) if shown.returncode == 0 else []
    check(
        "4b: prompt-show lists the runs that sent the version",
        sorted(x["run_id"] for x in runs_shown) == sorted(str(i) for i in ids),
        (shown.stdout[-400:], shown.stderr[-300:]),
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
