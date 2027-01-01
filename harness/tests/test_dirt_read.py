#!/usr/bin/env python3
"""A promotion refuses a dirty run only when it read a changed file (RFC-044 H, ADR-0038).

  EVAL_STORE=files python tests/test_dirt_read.py        (and EVAL_STORE=sqlite)

In a git project with a custom adapter, $0 and offline. A run records `build.dirty` (what git says of the tree) and
`build.dirt_read` (the changed paths among the files it read, observed by an audit hook). Here:

- Recce's case: a reporting script the run never opens, new or modified, makes the run dirty with nothing read: the
  page says "dirty: 1 file it did not read" and the promotion goes through without `--allow-dirty`;
- a modified config the adapter opens, a modified module it imports, a modified script it runs as a child process, and a
  file the adapter declares in `READS` for a child it runs, are in `dirt_read`, and the promotion is refused naming them;
- a child process's own undeclared read is the one that is not seen (the limit, ADR-0038);
- a file the run reads on every item and that is edited while it runs (a tree clean when it began, a file dirty
  when it began and edited again, a file edited and put back) makes the run dirty with that file in `dirt_read`; a
  module imported before the pass began and edited after it is the code that ran, and stays clean;
- a run without `dirt_read`, or with `dirt_unobserved`, is refused as every dirty run was; `--allow-dirty` still promotes;
- a resume adds its process's reads to the stopped run's, and a resume of a run that recorded none records none;
- a re-score carries its parent's `dirt_read` and adds what it read itself (its scorer).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-dirt-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF", "DIRT_DECLARE"):
    os.environ.pop(k, None)
os.environ.setdefault("EVAL_STORE", "files")
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _cli  # noqa: E402
import _foreign  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture", PYTHONDONTWRITEBYTECODE="1")
b = _foreign.Build(proj, env)

DS = "ds_v1"
GOAL = "g_dirt"

ADAPTER = '''"""A custom adapter: what it reads is what the mode says."""
import json
import os
import subprocess
import sys
from pathlib import Path

from evaluation_harness.adapter import Result

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
PRIMARY_METRIC = "pass"
READS = ["tools/declared.txt"] if os.environ.get("DIRT_DECLARE") else []
if os.environ.get("IMPORT_HELPER"):
    import helper  # imported once, when the adapter is loaded


def call_system(text, params):
    mode = params.get("mode", "plain")
    if os.environ.get("READ_SETTINGS"):
        (ROOT / "settings.json").read_text(encoding="utf-8")
    # an edit in flight: WRITE_AT is {"<last word of the item>": {"<file>": "<content>"}}
    for rel, body in json.loads(os.environ.get("WRITE_AT", "{}")).get(text.split()[-1], {}).items():
        # saved the way an editor saves: a temp file moved over the target, so the target is not opened to write
        (ROOT / ".cache").mkdir(exist_ok=True)
        tmp = ROOT / ".cache" / "edit.tmp"
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, ROOT / rel)
    if mode == "config":
        json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    elif mode == "module":
        import helper

        helper.shout(text)
    elif mode == "child":
        subprocess.run([sys.executable, str(ROOT / "tools" / "child.py")], check=True)
    elif mode == "declared":
        subprocess.run([sys.executable, "-c", "pass"], check=True)
    elif mode == "dot":
        subprocess.run([sys.executable, "-c", "pass", "."], check=True, cwd=ROOT)
    elif mode == "subdir":
        subprocess.run([sys.executable, "-c", "pass", "tools"], check=True, cwd=ROOT)
    if os.environ.get("STOP_AT") and text.split()[-1] == os.environ["STOP_AT"]:
        raise KeyboardInterrupt
    return Result(output=text, tokens_in=3, tokens_out=3, cost_usd=0.0)


def score(output, reference=None):
    return {"pass": 1.0}
'''
FILES = {
    "settings.json": '{"k": 1}\n',
    "helper.py": "def shout(text):\n    return text.upper()\n",
    "plot.py": "print('a plot')\n",
    "tools/child.py": "print('child')\n",
    "tools/declared.txt": "data a child would read\n",
    ".gitignore": "data/project.sqlite*\n__pycache__/\n.build/\n.cache/\n",
}
SYSTEMS = ("plain", "config", "module", "child", "declared", "dot", "subdir")


def evh(*args, **more):
    return _cli.run(proj, {**env, **more}, *args)


def said(r):
    return r.stdout + r.stderr


def git(*args):
    r = subprocess.run(
        ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=proj,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        encoding="utf-8",
    )  # nosec B603 B607
    return r.stdout


def write(rel, text):
    (proj / rel).parent.mkdir(parents=True, exist_ok=True)
    (proj / rel).write_text(text, encoding="utf-8")


def reset():
    """The tree as committed: modified files restored, the new ones removed, and what a promotion wrote committed."""
    git("checkout", "--", ".")
    (proj / "report.py").unlink(missing_ok=True)
    git("add", "-A")
    git("commit", "-qm", "what the last step wrote", "--allow-empty")


def build_of(rid):
    first = model_runs.first_score(rid)
    return ((model_runs.record(first) if first else model_runs.run(rid)) or {}).get("build") or {}


def run(rid, system, *more, **e):
    return evh("run", "create", rid, "--system", f"s_{system}", "--dataset", DS, *more, **e)


def promote(rid, *extra):
    return evh(
        "run", "promote", rid, "--goal", GOAL, "--reason", f"{rid} is the baseline for this fixture.",
        "--by", "ana", *extra,
    )  # fmt: skip


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:400]}")
    return fn


def listed(rid):
    """The run's line in `evh run list` and its entry in `--json`."""
    text = next((ln for ln in evh("run", "list").stdout.splitlines() if ln.startswith(rid + " ")), "")
    rows = json.loads(evh("run", "list", "--json").stdout)["result"]["runs"]
    return text, next((x for x in rows if x["run_id"] == rid), {})


try:
    b.init()
    git("init", "-q")
    (proj / "adapter.py").write_text(ADAPTER, encoding="utf-8")
    for rel, text in FILES.items():
        write(rel, text)
    b.source(DS, {f"i{i}": f"text {i}" for i in range(3)})
    for name in SYSTEMS:
        b.put(f"systems/s_{name}.yaml", f"system_id: s_{name}\nparams:\n  provider: stub\n  mode: {name}\n")
    b.put(f"goals/{GOAL}.yaml", _foreign._goal(GOAL, "pass", "higher", [DS]))
    git("add", "-A")
    git("commit", "-qm", "the project")

    @part
    def a_clean_tree_records_nothing_to_read():
        r = run("r_clean", "plain")
        bld = build_of("r_clean")
        check(
            "setup: a run on the committed tree is clean and records no `dirt_read`",
            r.returncode == 0 and bld.get("dirty") is False and "dirt_read" not in bld,
            (said(r)[-300:], bld, git("status", "--porcelain")),
        )

    # -- 1: Recce's case ---------------------------------------------------------------------------------------------
    @part
    def a_script_the_run_never_opens():
        for label, edit in (
            ("a new, untracked script", lambda: write("report.py", "print('report')\n")),
            ("a modified, tracked script", lambda: write("plot.py", "print('a better plot')\n")),
        ):
            reset()
            edit()
            rid = "r_report_" + ("new" if "new" in label else "mod")
            r = run(rid, "plain")
            bld = build_of(rid)
            check(
                f"{label} the run never opens: the run is dirty and read none of it (`dirt_read` is empty)",
                r.returncode == 0 and bld.get("dirty") is True and bld.get("dirt_read") == [],
                (said(r)[-300:], bld),
            )
            line, row = listed(rid)
            check(
                f"{label}: `run list` says 'dirty: 1 file it did not read', in the line and in --json",
                "[dirty: 1 file it did not read]" in line
                and row.get("dirt") == "dirty: 1 file it did not read",
                (line, row),
            )
            p = promote(rid)
            check(
                f"{label}: the promotion goes through without --allow-dirty, and says it was dirty",
                p.returncode == 0 and "1 file it did not read" in said(p),
                said(p)[-500:],
            )

    # -- 2, 3, 4: what the run reads ----------------------------------------------------------------------------------
    @part
    def a_config_the_adapter_opens():
        reset()
        write("settings.json", '{"k": 2}\n')
        r = run("r_config", "config")
        bld = build_of("r_config")
        check(
            "a modified config the adapter opens: it is in `dirt_read`",
            r.returncode == 0 and bld.get("dirt_read") == ["settings.json"],
            (said(r)[-300:], bld),
        )
        p = promote("r_config")
        check(
            "the promotion of that run is refused, naming the file it read",
            p.returncode != 0 and "not-allowed" in said(p) and "dirty: it read settings.json" in said(p),
            said(p)[-500:],
        )
        text, _row = listed("r_config")
        check("run list says which file", "[dirty: it read settings.json]" in text, text)
        pub = json.loads(evh("run", "list", "--json", EVH_PUBLIC="1").stdout)["result"]["runs"]
        prow = next((x for x in pub if x["run_id"] == "r_config"), {})
        check(
            "a public server's run list gives the count of the changed files a run read, not their paths",
            prow.get("dirt_read_count") == 1
            and "dirt_read" not in prow
            and "settings.json" not in json.dumps(pub)
            and prow.get("dirt") == "dirty: it read 1 changed file",
            prow,
        )
        check(
            "... and the local list keeps the paths",
            _row.get("dirt_read") == ["settings.json"] and "dirt_read_count" not in _row,
            _row,
        )

    @part
    def a_module_the_adapter_imports():
        reset()
        write("helper.py", "def shout(text):\n    return text.upper() + '!'\n")
        r = run("r_module", "module")
        bld = build_of("r_module")
        p = promote("r_module")
        check(
            "a modified module the adapter imports from the project: it is in `dirt_read`, and the promotion is refused",
            r.returncode == 0 and "helper.py" in (bld.get("dirt_read") or []) and p.returncode != 0,
            (said(r)[-300:], bld, said(p)[-300:]),
        )

    @part
    def a_script_the_adapter_runs():
        reset()
        write("tools/child.py", "print('child, changed')\n")
        r = run("r_child", "child")
        bld = build_of("r_child")
        p = promote("r_child")
        check(
            "an adapter that runs a modified project script as a child process: the script is in `dirt_read`, refused",
            r.returncode == 0 and bld.get("dirt_read") == ["tools/child.py"] and p.returncode != 0,
            (said(r)[-300:], bld, said(p)[-300:]),
        )
        reset()
        write("report.py", "print('report')\n")
        r = run("r_child_other", "child")
        bld = build_of("r_child_other")
        check(
            "the same child process with another file changed: the run is dirty, read none of it, and promotes",
            r.returncode == 0 and bld.get("dirt_read") == [] and promote("r_child_other").returncode == 0,
            (said(r)[-300:], bld),
        )

    # -- 5: READS, and the limit ---------------------------------------------------------------------------------------
    @part
    def reads_declared_and_not():
        reset()
        write("tools/declared.txt", "changed\n")
        r = run("r_undeclared", "declared")
        bld = build_of("r_undeclared")
        check(
            "the limit: a child process's own read that the adapter does not declare is not seen (nothing read, promotes)",
            r.returncode == 0 and bld.get("dirt_read") == [] and promote("r_undeclared").returncode == 0,
            (said(r)[-300:], bld),
        )
        r = run("r_declared", "declared", DIRT_DECLARE="1")
        bld = build_of("r_declared")
        p = promote("r_declared")
        check(
            "READS declared by the adapter: the declared file, changed, is in `dirt_read`, and the promotion is refused",
            r.returncode == 0 and bld.get("dirt_read") == ["tools/declared.txt"] and p.returncode != 0,
            (said(r)[-300:], bld, said(p)[-300:]),
        )
        reset()
        r = run("r_declared_clean", "declared", DIRT_DECLARE="1")
        check(
            "READS declared and the file committed: nothing to refuse",
            r.returncode == 0 and build_of("r_declared_clean").get("dirty") is False,
            said(r)[-300:],
        )

    # -- 1a: a file edited while the run reads it ----------------------------------------------------------------------
    def edit_at(item, **files):
        return json.dumps({item: {k.replace("__", "."): v for k, v in files.items()}})

    @part
    def a_file_edited_while_the_run_reads_it():
        reset()
        check("setup: the tree is clean when the next run begins", git("status", "--porcelain") == "")
        r = run("r_mid", "plain", READ_SETTINGS="1", WRITE_AT=edit_at("1", settings__json='{"k": 9}\n'))
        bld = build_of("r_mid")
        check(
            "a clean tree, a file read on every item and edited at item 1: the run is dirty with it in `dirt_read`",
            r.returncode == 0 and bld.get("dirty") is True and bld.get("dirt_read") == ["settings.json"],
            (said(r)[-300:], bld),
        )
        p = promote("r_mid")
        check(
            "... and the promotion is refused, naming the file",
            p.returncode != 0 and "not-allowed" in said(p) and "dirty: it read settings.json" in said(p),
            said(p)[-500:],
        )
        reset()
        back = json.dumps(
            {"1": {"settings.json": '{"k": 9}\n'}, "2": {"settings.json": FILES["settings.json"]}}
        )
        r = run("r_mid_back", "plain", READ_SETTINGS="1", WRITE_AT=back)
        bld = build_of("r_mid_back")
        check(
            "edited at item 1 and put back at item 2 (git sees no change to it at the end): still dirty, the file in `dirt_read`",
            r.returncode == 0
            and git("diff", "--stat", "--", "settings.json") == ""
            and bld.get("dirty") is True
            and bld.get("dirt_read") == ["settings.json"]
            and promote("r_mid_back").returncode != 0,
            (said(r)[-300:], bld),
        )
        reset()
        r = run("r_mid_unread", "plain", WRITE_AT=edit_at("1", report__py="print('x')\n"))
        bld = build_of("r_mid_unread")
        check(
            "a file the run never opens, written at item 1: the run stays clean",
            r.returncode == 0 and bld.get("dirty") is False and "dirt_read" not in bld,
            (said(r)[-300:], bld),
        )
        reset()
        write("settings.json", '{"k": 7}\n')
        r = run("r_mid_dirty", "plain", READ_SETTINGS="1", WRITE_AT=edit_at("1", settings__json='{"k": 8}\n'))
        bld = build_of("r_mid_dirty")
        check(
            "a file dirty when the run began and edited again: dirty, in `dirt_read`, refused",
            r.returncode == 0
            and bld.get("dirt_read") == ["settings.json"]
            and promote("r_mid_dirty").returncode != 0,
            (said(r)[-300:], bld),
        )
        reset()
        r = run(
            "r_mid_module",
            "module",
            IMPORT_HELPER="1",
            WRITE_AT=edit_at("1", helper__py="def shout(text):\n    return text\n"),
        )
        bld = build_of("r_mid_module")
        check(
            "a module imported when the adapter loaded and edited at item 1: the old code ran, the run stays clean",
            r.returncode == 0 and bld.get("dirty") is False and "dirt_read" not in bld,
            (said(r)[-300:], bld),
        )
        reset()
        r = run(
            "r_mid_lazy", "module", WRITE_AT=edit_at("0", helper__py="def shout(text):\n    return text\n")
        )
        bld = build_of("r_mid_lazy")
        check(
            "a module edited and then imported for the first time in the pass: the new code ran, dirty, in `dirt_read`",
            r.returncode == 0 and bld.get("dirt_read") == ["helper.py"],
            (said(r)[-300:], bld),
        )
        reset()
        r = run(
            "r_mid_stop",
            "plain",
            READ_SETTINGS="1",
            STOP_AT="2",
            WRITE_AT=edit_at("1", settings__json='{"k": 9}\n'),
        )
        stopped = (model_runs.run("r_mid_stop") or {}).get("build") or {}
        check(
            "a run stopped after the edit records it too",
            r.returncode != 0
            and stopped.get("dirty") is True
            and stopped.get("dirt_read") == ["settings.json"],
            (said(r)[-300:], stopped),
        )
        git("add", "-A")
        git("commit", "-qm", "the edit the stopped run read")
        r = run("r_mid_resumed", "plain", "--resume", "r_mid_stop")
        bld = build_of("r_mid_resumed")
        check(
            "its resume on the tree with the edit committed stays dirty with the file in `dirt_read`, refused",
            r.returncode == 0
            and bld.get("dirt_read") == ["settings.json"]
            and promote("r_mid_resumed").returncode != 0,
            (said(r)[-300:], bld),
        )

    # -- 6, 7: a run that predates the field, and the flag ------------------------------------------------------------
    def with_build(src, name, build):
        """A copy of a run under a new id, with another build (a record as an older harness wrote it)."""
        with _runstore._InProject(proj) as data:
            s, d = data / "runs" / src, data / "runs" / name
            _runstore.copy_run(s, d)
            first = model_runs.first_score(s)
            _runstore.copy_run(first, d / "scores" / first.name)
            sd, meta = d / "scores" / first.name, model_runs.meta(first)
            m = model_runs.record(sd)
            m["run_id"] = name
            m["build"] = build
            model_runs.write_run(name, {**(model_runs.run(d) or {}), **model_runs.run_part(m)})
            model_runs.write_score(
                name, meta["scorer"], meta["reference"], m, label_as=meta["label"], first=True
            )

    @part
    def an_old_record_and_the_flag():
        base = build_of("r_report_new")
        old = {k: v for k, v in base.items() if k not in ("dirt_read", "dirt_count")}
        with_build("r_report_new", "r_old", old)
        p = promote("r_old")
        check(
            "a dirty run with no `dirt_read` (made before 0.9.0): refused as before, saying it was not recorded",
            p.returncode != 0 and "not-allowed" in said(p) and "what it read was not recorded" in said(p),
            said(p)[-500:],
        )
        text, row = listed("r_old")
        check(
            "run list says it for that run: what it read was not recorded",
            "what it read was not recorded" in text and row.get("dirt_read") is None,
            (text, row),
        )
        with_build(
            "r_report_new",
            "r_unobserved",
            {**old, "dirt_unobserved": "the audit hook could not be installed"},
        )
        p = promote("r_unobserved")
        check(
            "a run whose reads could not be observed: refused, naming why",
            p.returncode != 0 and "audit hook could not be installed" in said(p),
            said(p)[-500:],
        )
        with_build("r_report_new", "r_bad", {**old, "dirt_read": "settings.json"})
        check("a `dirt_read` that is not a list: refused", promote("r_bad").returncode != 0)
        p = promote("r_old", "--allow-dirty")
        check("--allow-dirty still promotes a dirty run", p.returncode == 0, said(p)[-500:])
        p = promote("r_config", "--allow-dirty")
        check(
            "--allow-dirty still promotes a run that read a changed file", p.returncode == 0, said(p)[-500:]
        )

    @part
    def a_process_given_the_project_itself():
        reset()
        write("report.py", "print('report')\n")
        r = run("r_dot", "dot")
        bld = build_of("r_dot")
        check(
            "a child process given `.` (the project itself) does not mark every changed file read: `dirt_read` is empty",
            r.returncode == 0 and bld.get("dirty") is True and bld.get("dirt_read") == [],
            (said(r)[-300:], bld),
        )
        p = promote("r_dot")
        check("... and its promotion goes through", p.returncode == 0, said(p)[-400:])
        reset()
        write("tools/child.py", "print('child, changed')\n")
        write("report.py", "print('report')\n")
        r = run("r_subdir", "subdir")
        bld = build_of("r_subdir")
        check(
            "a child process given a subdirectory still reads what is changed under it (and only that)",
            r.returncode == 0 and bld.get("dirt_read") == ["tools/child.py"],
            (said(r)[-300:], bld),
        )

    # -- 8: a resume adds its reads ---------------------------------------------------------------------------------------
    @part
    def a_resume_adds_its_reads():
        reset()
        write("settings.json", '{"k": 3}\n')
        write("report.py", "print('report')\n")
        r = run("r_stop", "plain", READ_SETTINGS="1", STOP_AT="2")
        stopped = model_runs.run("r_stop") or {}
        check(
            "a stopped run records what it read so far, in its identity",
            r.returncode != 0 and (stopped.get("build") or {}).get("dirt_read") == ["settings.json"],
            (said(r)[-300:], stopped.get("build")),
        )
        r = run("r_resumed", "plain", "--resume", "r_stop")
        bld = build_of("r_resumed")
        check(
            "its resume reads nothing of settings.json itself, and its record still holds it (never replaced)",
            r.returncode == 0
            and bld.get("dirt_read") == ["settings.json"]
            and promote("r_resumed").returncode != 0,
            (said(r)[-300:], bld),
        )
        # a stop that left no record of its reads (a killed process): the resume records none, and is refused
        ident = dict(model_runs.run("r_stop") or {})
        ident["build"] = {k: v for k, v in ident["build"].items() if k != "dirt_read"}
        model_runs.write_run("r_stop", ident)
        r = run("r_resumed2", "plain", "--resume", "r_stop")
        bld = build_of("r_resumed2")
        p = promote("r_resumed2")
        check(
            "a resume of a run that recorded no reads: `dirt_unobserved`, no `dirt_read`, and the promotion is refused",
            r.returncode == 0
            and "dirt_read" not in bld
            and "did not record what it read" in bld.get("dirt_unobserved", "")
            and p.returncode != 0,
            (said(r)[-300:], bld, said(p)[-300:]),
        )

        # edit, stop, commit the edit, resume: the tree is clean now, and the stopped run's reads still stand
        reset()
        write("settings.json", '{"k": 5}\n')
        r = run("r_stop3", "plain", READ_SETTINGS="1", STOP_AT="2")
        git("add", "-A")
        git("commit", "-qm", "the edit the stopped run read")
        r = run("r_resumed3", "plain", "--resume", "r_stop3")
        bld = build_of("r_resumed3")
        p = promote("r_resumed3")
        check(
            "a resume after the edit was committed: still dirty, the stopped run's `dirt_read` kept, the promotion "
            "refused and the page names the file",
            r.returncode == 0
            and bld.get("dirty") is True
            and bld.get("dirt_read") == ["settings.json"]
            and p.returncode != 0
            and "settings.json" in said(p),
            (said(r)[-300:], bld, said(p)[-300:]),
        )
        ident = dict(model_runs.run("r_stop3") or {})
        ident["build"] = {k: v for k, v in ident["build"].items() if k != "dirt_read"}
        model_runs.write_run("r_stop3", ident)
        git("add", "-A")
        git("commit", "-qm", "what the resume wrote", "--allow-empty")
        r = run("r_resumed4", "plain", "--resume", "r_stop3")
        bld = build_of("r_resumed4")
        check(
            "the same after a stop that recorded no reads: dirty, unobserved, refused",
            r.returncode == 0
            and bld.get("dirty") is True
            and "dirt_read" not in bld
            and "did not record what it read" in bld.get("dirt_unobserved", "")
            and promote("r_resumed4").returncode != 0,
            (said(r)[-300:], bld),
        )

    # -- 9: a re-score carries its parent's -----------------------------------------------------------------------------
    @part
    def a_rescore_carries_the_parents():
        reset()
        write("settings.json", '{"k": 4}\n')
        r = run("r_parent", "config")
        check(
            "setup: the parent read settings.json",
            build_of("r_parent").get("dirt_read") == ["settings.json"],
            said(r)[-300:],
        )
        reset()
        (proj / "adapter.py").write_text(
            ADAPTER.replace('{"pass": 1.0}', '{"pass": 1.0, "again": 1.0}'), encoding="utf-8"
        )
        r = evh("run", "rescore", "--dataset", DS, "--match", "s_config", "--json")
        done = json.loads(r.stdout)["result"]["rescored"] if r.returncode == 0 else []
        recs = [model_runs.record(Path(d)) or {} for d in done]
        reads = [(x.get("build") or {}).get("dirt_read") for x in recs]
        check(
            "a re-score's record carries its parent's `dirt_read` and adds its own scorer file",
            r.returncode == 0
            and recs
            and all(x and "settings.json" in x and "adapter.py" in x for x in reads),
            (said(r)[-400:], reads),
        )
        (proj / "adapter.py").write_text(ADAPTER, encoding="utf-8")

    # -- the other answers that say dirty -----------------------------------------------------------------------------
    @part
    def compare_and_label_say_which():
        r = evh("run", "compare", "--baseline", "r_report_new", "--candidate", "r_config")
        check(
            "run compare says which files each dirty side read",
            r.returncode == 0
            and "baseline: dirty: 1 file it did not read" in r.stdout
            and "candidate: dirty: it read settings.json" in r.stdout,
            said(r)[-600:],
        )
        r = evh(
            "run",
            "compare",
            "--baseline",
            "r_report_new",
            "--candidate",
            "r_config",
            "--json",
            EVH_PUBLIC="1",
        )
        check(
            "a public server's run compare gives the count of the changed files a side read, not their paths",
            r.returncode == 0
            and "settings.json" not in r.stdout
            and "dirty: it read 1 changed file" in r.stdout,
            said(r)[-600:],
        )
        r = evh("label", "from-run", "lab_dirty", "--run", "r_config", "--by", "ana")
        check(
            "label from-run still refuses a dirty run, and names which file it read",
            r.returncode != 0 and "dirty: it read settings.json" in said(r),
            said(r)[-500:],
        )
        r = evh("label", "from-run", "lab_dirty", "--run", "r_report_new", "--by", "ana")
        check(
            "label from-run refuses a dirty run that read nothing changed, as before (the gate is the promotion's)",
            r.returncode != 0 and "1 file it did not read" in said(r),
            said(r)[-500:],
        )

    @part
    def show_and_baseline_list_say_which():
        r = evh("run", "show", "r_config")
        check(
            "run show says which file a dirty run read",
            r.returncode == 0 and "dirty: it read settings.json" in r.stdout,
            said(r)[-400:],
        )
        row = json.loads(evh("run", "show", "r_config", "--json").stdout)["result"]
        check(
            "... and --json gives `dirty`, `dirt_read` and the sentence",
            row.get("dirty") is True
            and row.get("dirt_read") == ["settings.json"]
            and row.get("dirt") == "dirty: it read settings.json",
            row,
        )
        r = evh("run", "show", "r_report_new")
        check(
            "run show of a dirty run that read nothing changed says so",
            "dirty: 1 file it did not read" in r.stdout,
            said(r)[-400:],
        )
        r = evh("run", "show", "r_old")
        check(
            "run show of a dirty run that recorded no reads says so",
            "what it read was not recorded" in r.stdout,
            said(r)[-400:],
        )
        r = evh("run", "show", "r_clean")
        check(
            "run show of a clean run says nothing of dirt",
            r.returncode == 0 and "dirty" not in r.stdout,
            said(r)[-400:],
        )
        r = evh("run", "show", "r_config", EVH_PUBLIC="1")
        check(
            "a public server does not serve run show at all (a run's error may quote an item): no path leaves there",
            r.returncode != 0 and "settings.json" not in said(r),
            said(r)[-300:],
        )
        r = evh("baseline", "list", "--all-versions")
        check(
            "baseline list says which files the promoted dirty runs read, in the history too",
            r.returncode == 0
            and "r_config" in r.stdout
            and "[dirty: it read settings.json]" in r.stdout
            and "[dirty: 1 file it did not read]" in r.stdout
            and "[dirty: what it read was not recorded" in r.stdout,
            r.stdout[-1500:],
        )
        got = json.loads(evh("baseline", "list", "--all-versions", "--json").stdout)["result"]["baselines"]
        hist = {h["promoted_from"]: h for x in got for h in [*x["history"], x]}
        check(
            "... and --json gives `dirty`, `dirt_read` and `dirt` on the version",
            hist["r_config"].get("dirty") is True
            and hist["r_config"].get("dirt_read") == ["settings.json"]
            and hist["r_config"].get("dirt") == "dirty: it read settings.json"
            and hist["r_old"].get("dirt_read") is None
            and "dirt" in hist["r_old"],
            {k: v for k, v in hist.items() if k in ("r_config", "r_old")},
        )
        r = evh("baseline", "list", "--all-versions", "--json", EVH_PUBLIC="1")
        check(
            "a public server's baseline list names no path",
            r.returncode == 0 and "settings.json" not in r.stdout and '"dirt_read_count": 1' in r.stdout,
            r.stdout[-600:],
        )

    # -- the helper's own cases, no run -------------------------------------------------------------------------------
    @part
    def the_matching():
        from evaluation_harness import _reads  # noqa: PLC0415

        lines = [" M a.py", "?? newdir/", "R  old.py -> new.py", '?? "n\\303\\251e.txt"']
        got = [p for p, _e in _reads._paths_of(lines)]
        check(
            "the changed paths of git's lines: a rename names both, an untracked folder keeps its slash, an escaped name is flagged",
            got == ["a.py", "newdir/", "old.py", "new.py", "n\\303\\251e.txt"]
            and [e for _p, e in _reads._paths_of(lines)][-1] is True,
            got,
        )
        check(
            "says: a run that recorded nothing, nothing read, and some read",
            _reads.says({"dirty": True}).startswith("dirty: what it read was not recorded")
            and _reads.says({"dirt_read": [], "dirt_count": 3}) == "dirty: 3 files it did not read"
            and _reads.says({"dirt_read": ["a.py"]}) == "dirty: it read a.py"
            and not _reads.allows({"dirty": True})
            and _reads.allows({"dirt_read": []})
            and not _reads.allows({"dirt_read": [], "dirt_unobserved": "x"}),
        )
        parent = {"dirty": True, "dirt_read": [], "dirt_count": 1}
        outside = _reads.settle_derived(dict(parent))
        check(
            "a derivation made with no recording open (a judge, a sheet import) leaves a dirty source's record unobserved; "
            "a source that recorded nothing stays so; a clean one is untouched",
            "dirt_read" not in outside
            and "no recording was open" in outside["dirt_unobserved"]
            and _reads.settle_derived({"dirty": True}) == {"dirty": True}
            and _reads.settle_derived({"dirty": False}) == {"dirty": False},
            outside,
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
