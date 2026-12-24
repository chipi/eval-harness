#!/usr/bin/env python3
"""The data commands (PRD-016, UXS-004), on both stores, and the retired Configure page's absence.

    python tests/test_data_page.py

In a tutorial project with a dataset, two runs, a goal, kept as files and then moved into its database:

  - evh data list: the store, the settings folders with their counts, the data folders; a folder; --find.
  - evh data show: a setting's text, size, sha256; a run's file says what writes it.
  - evh data set --check: a YAML error with its line, a schema error, an id that is not the file name; nothing saved.
  - evh data set: a valid change saved and read back; --new refuses a name taken; a harness-written file, a path
    outside data/ and Python are refused.
  - evh data set --set / --unset and data-show --fields: one field changed, the file's comments and every other line
    kept; a field the schema requires, unset, is refused and nothing is saved.
  - evh data delete: --dry-run names what a run takes; a setting, then a run, deleted (its outputs and rows with it);
    a dataset refused.
  - The Configure page is retired (PRD-017 decision 4): no page, no scripts, and no /api/data route, locally or on a
    public server; the server still serves an .html under data/ sandboxed, refuses another Host and a path outside
    data/, and answers many requests at once.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS / "tools"))  # _wheel, shared with the deploy
import _wheel  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

#: The package as `pip install` lays it out (built once per process): the commands run from it, as a project runs
#: them, so a file the package leaves out fails here.
_SITE: list[Path] = []


def site() -> Path:
    if not _SITE:
        tmp = Path(tempfile.mkdtemp(prefix="evh-datapage-site-"))
        atexit.register(shutil.rmtree, tmp, True)
        _SITE.append(_wheel.install(tmp / "site-packages"))
    return _SITE[0]


GOOD_GOAL_EDIT = "# the margin a person changed on the page\n"
#: The sqlite case's run files before they moved into the database: {path under data/: sha256}, and how many files
#: runs/ held (`runs/ files`).
ON_DISK: dict[str, str] = {}


def setup(store: str) -> tuple[Path, dict]:
    proj = Path(tempfile.mkdtemp(prefix=f"evh-datapage-{store}-"))
    env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-data-page", PYTHONPATH=str(site()))
    for k in ("EVAL_DATA_DIR", "EVAL_STORE", "EVAL_MAX_COST_USD"):
        env.pop(k, None)

    def evh(*args: str) -> None:
        r = subprocess.run([sys.executable, "-m", "evaluation_harness", *args], cwd=proj, env=env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8")  # fmt: skip
        if r.returncode:
            raise SystemExit(f"setup: evh {' '.join(args)} failed:\n{r.stdout}{r.stderr}")

    evh("init", "--store", "files", "--tutorial")
    shutil.copy(proj / "tutorial/fields/tickets.yaml", proj / "data/fields/")
    evh("dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets", "--fieldset", "tickets",
        "--fields", "tutorial/ticket_fields.csv")  # fmt: skip
    evh("dataset", "materialize", "tickets_v1")
    (proj / "data/systems").mkdir(exist_ok=True)
    for f in (proj / "tutorial/systems").glob("tickets_*.yaml"):
        shutil.copy(f, proj / "data/systems/")
    for arm in ("lead1", "lead2"):
        evh("run", "create", "--system", f"tickets_{arm}_v1", "--dataset", "tickets_v1")
    shutil.copy(proj / "tutorial/goals/tickets_summary.yaml", proj / "data/goals/")
    # a page that landed under data/ (a fetched source, a capture record): served, never as this server's own page
    (proj / "data/sources").mkdir(parents=True, exist_ok=True)
    (proj / "data/sources/page.html").write_text(
        "<script>fetch('/api/data/store')</script>", encoding="utf-8"
    )
    if store == "sqlite":
        runs = proj / "data/runs"
        ON_DISK.update({
            str(f.relative_to(proj / "data")): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in runs.rglob("*") if f.name in ("outputs.jsonl", "predictions.jsonl")
        })  # fmt: skip
        ON_DISK["runs/ files"] = str(sum(1 for f in runs.rglob("*") if f.is_file()))
        (proj / "config.yaml").write_text("store: sqlite\n", encoding="utf-8")
        env["EVAL_STORE"] = "sqlite"
        evh("data", "move", "--to", "sqlite")
    evh("catalog", "build")
    return proj, env


def cli(proj: Path, env: dict, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "evaluation_harness", *args], cwd=proj, env=env,
                          capture_output=True, text=True, input=stdin, encoding="utf-8")  # fmt: skip


#: Each local server's token, by port (`serve` reads it; `http` sends it).
TOKEN: dict[int, str] = {}


def serve(proj: Path, env: dict, *extra: str) -> tuple:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = proj / "serve.log"
    with open(log, "w", encoding="utf-8") as fh:
        p = subprocess.Popen([sys.executable, "-m", "evaluation_harness", "catalog", "serve", "--port", str(port), *extra],
                             cwd=proj, env=env, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)  # fmt: skip
    for _ in range(150):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)  # nosec B310
            break
        except Exception:  # noqa: BLE001 - not up yet
            if p.poll() is not None:
                raise SystemExit(f"catalog-serve exited:\n{log.read_text(encoding='utf-8')}") from None
            time.sleep(0.1)
    tok = proj / ".build" / "api-token"
    if tok.is_file():
        TOKEN[port] = tok.read_text(encoding="utf-8").strip()
    return p, port


def http(
    port: int,
    method: str,
    route: str,
    body: str | None = None,
    headers: dict | None = None,
    host: str | None = None,
):
    headers = dict(headers or {})
    if route.startswith("/api/") and TOKEN.get(port) and "Authorization" not in headers:
        headers["Authorization"] = (
            f"Bearer {TOKEN[port]}"  # the server's token (RFC-026), unless a test sends its own
        )
    req = urllib.request.Request(f"http://127.0.0.1:{port}{route}", data=body.encode() if body is not None else None,
                                 method=method, headers=headers)  # fmt: skip
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - the test's own server  # nosec B310
            raw = r.read()
            return r.status, json.loads(raw) if raw[:1] in (b"{", b"[") else raw
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


W = {"X-EVH-Data": "1", "Content-Type": "application/json; charset=utf-8"}


def _delete_checks(store: str, proj: Path, env: dict, run: str) -> None:
    """The data-rm commands: a setting, a refused dataset, and a run deleted whole (the core-not-cli plan, P1)."""
    r = cli(proj, env, "data", "delete", "systems/tickets_lead3_v1.yaml", "--dry-run")
    check(f"{store}: data-rm --dry-run deletes nothing", r.returncode == 0 and "would delete" in r.stdout
          and cli(proj, env, "data", "show", "systems/tickets_lead3_v1.yaml").returncode == 0, r.stdout)  # fmt: skip
    r = cli(proj, env, "data", "delete", "systems/tickets_lead3_v1.yaml", "--dry-run", "--json")
    check(f"{store}: data-rm --dry-run --json: the typed envelope alone on stdout",
          r.returncode == 0 and json.loads(r.stdout)["result"] == {
              "path": "systems/tickets_lead3_v1.yaml", "kind": "setting", "dry_run": True, "deleted": False, "notes": []},
          r.stdout + r.stderr[-200:])  # fmt: skip
    r = cli(proj, env, "data", "delete", "systems/tickets_lead3_v1.yaml")
    check(
        f"{store}: data-rm deletes a setting",
        r.returncode == 0 and cli(proj, env, "data", "show", "systems/tickets_lead3_v1.yaml").returncode != 0,
        r.stderr[-200:],
    )
    r = cli(proj, env, "data", "delete", "datasets/tickets_v1.json", "--dry-run")
    check(
        f"{store}: data-rm --dry-run refuses a dataset as data-rm would",
        "ERROR (not-allowed)" in r.stderr,
        r.stderr[-200:],
    )
    # A run is deleted whole: its record, its outputs, and every score under it with its rows.
    r = cli(proj, env, "data", "delete", run, "--dry-run")
    check(f"{store}: data-rm --dry-run names what a run takes, its score's rows with its outputs",
          r.returncode == 0 and "would delete the run" in r.stdout and "6 output(s), 6 row(s)" in r.stdout
          and cli(proj, env, "data", "show", f"{run}/run.json").returncode == 0, r.stdout + r.stderr[-200:])  # fmt: skip
    r = cli(proj, env, "data", "delete", run)
    left = [
        e for e in json.loads(cli(proj, env, "data", "list", "runs", "--json").stdout)["result"]["listing"]["entries"]
        if e["path"] == run
    ]  # fmt: skip
    check(f"{store}: data-rm deletes the run whole: no record, no outputs, no score",
          r.returncode == 0 and "6 output(s), 6 row(s)" in r.stdout and not left
          and cli(proj, env, "data", "show", f"{run}/run.json").returncode != 0
          and cli(proj, env, "data", "list", f"{run}/scores").returncode != 0, r.stdout + r.stderr[-200:])  # fmt: skip


def _listing_checks(store: str, proj: Path, env: dict, goal: str) -> tuple[str, str]:
    """data-ls and data-show over settings and runs; returns the goal's text and a run's path."""
    r = cli(proj, env, "data", "list")
    check(
        f"{store}: data-ls names the store, the settings folders and the data folders",
        r.returncode == 0 and f"store: {store}" in r.stdout and "systems" in r.stdout and "runs" in r.stdout,
        (r.stdout + r.stderr)[-400:],
    )
    r = cli(proj, env, "data", "list", "systems", "--json")
    names = (
        [e["name"] for e in json.loads(r.stdout)["result"]["listing"]["entries"]] if r.returncode == 0 else []
    )
    check(f"{store}: data-ls systems lists the systems", "tickets_lead1_v1.yaml" in names, names)
    r = cli(proj, env, "data", "list", "scorers", "--json")
    ls = json.loads(r.stdout)["result"]["listing"] if r.returncode == 0 else {}
    check(
        f"{store}: a settings folder not made yet lists empty, ready for its first file",
        ls.get("entries") == [] and ls.get("settings_folder") == "scorers",
        (r.stdout + r.stderr)[-300:],
    )
    r = cli(proj, env, "data", "list", "nothing-here")
    check(f"{store}: any other missing folder is refused", r.returncode != 0, r.stdout[-200:])
    r = cli(proj, env, "data", "list", "--find", "summary")
    check(f"{store}: data-ls --find finds the goal by name", goal in r.stdout, r.stdout[-300:])
    r = cli(proj, env, "data", "show", goal, "--json")
    f = json.loads(r.stdout)["result"]["file"] if r.returncode == 0 else {}
    before = f.get("text") or ""
    check(f"{store}: data-show: a goal's text, editable, its sha256", "goal_id: tickets_summary" in before
          and f.get("editable") is True and len(f.get("sha256", "")) == 64, f)  # fmt: skip
    run = next(
        e["path"]
        for e in json.loads(cli(proj, env, "data", "list", "runs", "--json").stdout)["result"]["listing"][
            "entries"
        ]
        if e["type"] == "run"
    )
    r = cli(proj, env, "data", "show", f"{run}/run.json")
    check(f"{store}: a run's file says it is written by evh run create and is not edited here",
          r.returncode == 0 and "written by evh run create" in r.stdout, r.stdout[-200:])  # fmt: skip
    return before, run


def _table_row_checks(store: str, proj: Path, env: dict, run: str) -> None:
    """A run's outputs and a score's rows: listed, counted and shown as files."""
    # A run's outputs and a score's rows are table rows in the database: still listed, counted and shown as the
    # files they were on disk before the move, byte for byte.
    listed = json.loads(cli(proj, env, "data", "list", run, "--json").stdout)["result"]["listing"]["entries"]
    score = next((e["path"] for e in listed if e["name"] == "scores"), "")
    sdir = json.loads(cli(proj, env, "data", "list", score, "--json").stdout)["result"]["listing"]["entries"][
        0
    ]["path"]
    shown = {}
    for name, where in (("outputs.jsonl", run), ("predictions.jsonl", sdir)):
        r = cli(proj, env, "data", "show", f"{where}/{name}", "--json")
        f = json.loads(r.stdout)["result"]["file"] if r.returncode == 0 else {}
        shown[name] = (f.get("sha256"), f.get("size"), f.get("kind"))
    in_listing = "outputs.jsonl" in [e["name"] for e in listed] and "predictions.jsonl" in [
        e["name"] for e in json.loads(cli(proj, env, "data", "list", sdir, "--json").stdout)["result"]["listing"]["entries"]
    ]  # fmt: skip
    runs_counted = next(
        d["files"] for d in json.loads(cli(proj, env, "data", "list", "--json").stdout)["result"]["overview"]["data"]
        if d["folder"] == "runs"
    )  # fmt: skip
    check(f"{store}: a run's outputs.jsonl and a score's predictions.jsonl are listed and shown, with their sha256",
          in_listing and all(s and k == "run-file" for s, _n, k in shown.values()), (in_listing, shown))  # fmt: skip
    found = json.dumps(
        json.loads(cli(proj, env, "data", "list", "--find", Path(run).name, "--json").stdout)["result"]
    )
    check(f"{store}: data-ls --find lists a run's outputs.jsonl and its scores' predictions.jsonl as the folder does",
          f"{run}/outputs.jsonl" in found and f"{sdir}/predictions.jsonl" in found, found[:600])  # fmt: skip
    if store == "sqlite":
        moved = {
            f"{run}/outputs.jsonl": shown["outputs.jsonl"][0],
            f"{sdir}/predictions.jsonl": shown["predictions.jsonl"][0],
        }
        check("sqlite: they are shown with the bytes they had as files, and runs/ counts the files it counted then",
              all(ON_DISK.get(k) == v for k, v in moved.items()) and str(runs_counted) == ON_DISK["runs/ files"],
              (moved, runs_counted, ON_DISK))  # fmt: skip


def _save_checks(store: str, proj: Path, env: dict, goal: str, before: str) -> None:
    """data-set --check and a save of a whole file: nothing saved on a problem."""
    # Checks: nothing saved on a problem.
    r = cli(
        proj,
        env,
        "data",
        "set",
        goal,
        "--file",
        "-",
        "--check",
        stdin="goal_id: tickets_summary\ntitle: [unclosed\n",
    )
    check(
        f"{store}: --check: a YAML error with its line",
        r.returncode == 1 and "not YAML (line" in r.stdout,
        r.stdout,
    )
    r = cli(
        proj,
        env,
        "data",
        "set",
        goal,
        "--file",
        "-",
        "--check",
        stdin=before.replace("goal_id: tickets_summary", "goal_id: other"),
    )
    check(
        f"{store}: --check: an id that is not the file name",
        r.returncode == 1 and "must be the file name" in r.stdout,
        r.stdout,
    )
    cfg = cli(proj, env, "data", "show", "systems/tickets_lead1_v1.yaml", "--text").stdout
    r = cli(
        proj,
        env,
        "data",
        "set",
        "systems/tickets_lead1_v1.yaml",
        "--file",
        "-",
        "--check",
        stdin=cfg,
    )
    check(f"{store}: --check: a system whose system_id is its file name passes",
          r.returncode == 0 and "passes the check: it parses, matches system.schema.json" in r.stdout, r.stdout)  # fmt: skip
    r = cli(proj, env, "data", "set", "systems/tickets_lead1_v1.yaml", "--file", "-", "--check",
            stdin=cfg.replace("system_id: tickets_lead1_v1", "system_id: other_v1"))  # fmt: skip
    check(f"{store}: --check: a system's id that is not the file name (it IS the file name now)",
          r.returncode == 1 and "must be the file name" in r.stdout, r.stdout)  # fmt: skip
    r = cli(
        proj,
        env,
        "data",
        "set",
        goal,
        "--file",
        "-",
        "--check",
        stdin="goal_id: tickets_summary\n",
    )
    check(
        f"{store}: --check: the schema's missing keys",
        r.returncode == 1 and "title: required" in r.stdout,
        r.stdout[-300:],
    )
    r = cli(proj, env, "data", "set", goal, "--file", "-", stdin="goal_id: tickets_summary\n")
    same = cli(proj, env, "data", "show", goal, "--text").stdout
    check(f"{store}: a failing put is refused and saves nothing", r.returncode != 0 and "ERROR (invalid-file)" in r.stderr
          and same == before, r.stderr[-300:])  # fmt: skip
    # A valid change, saved and read back.
    r = cli(proj, env, "data", "set", goal, "--file", "-", stdin=GOOD_GOAL_EDIT + before)
    check(f"{store}: a valid change is saved and reads back", r.returncode == 0 and "saved goals/tickets_summary.yaml" in r.stdout
          and cli(proj, env, "data", "show", goal, "--text").stdout == GOOD_GOAL_EDIT + before, (r.stdout + r.stderr)[-300:])  # fmt: skip
    r = cli(proj, env, "goal", "list")
    check(
        f"{store}: evh goal list reads the changed goal",
        r.returncode == 0 and "tickets_summary" in r.stdout,
        r.stderr[-300:],
    )
    r = cli(proj, env, "data", "set", goal, "--file", "-", "--new", stdin=before)
    check(
        f"{store}: --new refuses a name already taken",
        "ERROR (would-overwrite)" in r.stderr,
        r.stderr[-200:],
    )
    new_cfg = cli(proj, env, "data", "show", "systems/tickets_lead1_v1.yaml", "--text").stdout.replace(
        "system_id: tickets_lead1_v1", "system_id: tickets_lead3_v1"
    )
    r = cli(
        proj,
        env,
        "data",
        "set",
        "systems/tickets_lead3_v1.yaml",
        "--file",
        "-",
        "--new",
        stdin=new_cfg,
    )
    check(f"{store}: a new system is created", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def _field_checks(store: str, proj: Path, env: dict, run: str) -> None:
    """data-set one field at a time, and the targets data-set refuses."""
    # One field at a time, as the form saves: the comments and every other line kept.
    lead1 = "systems/tickets_lead1_v1.yaml"
    cfg_before = cli(proj, env, "data", "show", lead1, "--text").stdout
    r = cli(proj, env, "data", "set", lead1, "--set", "params.sentences=2")
    cfg_after = cli(proj, env, "data", "show", lead1, "--text").stdout
    changed = [(a, b) for a, b in zip(cfg_before.splitlines(), cfg_after.splitlines()) if a != b]
    check(f"{store}: data-put --set changes one line, the comments kept",
          r.returncode == 0 and changed == [("  sentences: 1", "  sentences: 2")]
          and len(cfg_before.splitlines()) == len(cfg_after.splitlines()) and cfg_after.startswith("# System"),
          (changed, (r.stdout + r.stderr)[-300:]))  # fmt: skip
    r = cli(proj, env, "data", "show", lead1, "--fields")
    check(f"{store}: data-show --fields prints the dotted keys --set takes",
          r.returncode == 0 and "params.sentences: 2" in r.stdout and "system_id: tickets_lead1_v1" in r.stdout, r.stdout[-300:])  # fmt: skip
    r = cli(proj, env, "data", "set", lead1, "--unset", "system_id")
    check(f"{store}: --unset of a required field is refused at its field; nothing saved",
          r.returncode == 1 and "system_id: required" in r.stdout
          and cli(proj, env, "data", "show", lead1, "--text").stdout == cfg_after, r.stdout[-300:])  # fmt: skip
    r = cli(proj, env, "data", "set", lead1, "--set", "params.sentences=2")
    check(
        f"{store}: a --set that changes nothing writes nothing",
        r.returncode == 0 and "nothing changed" in r.stdout,
        r.stdout,
    )
    r = cli(proj, env, "data", "set", lead1, "--set", "hypothesis.against=no_such_v1", "--set", "hypothesis.measure=overlap_f1",
            "--set", "hypothesis.direction=better", "--set", "hypothesis.statement=a claim")  # fmt: skip
    check(f"{store}: a change the schema allows but evh check refuses is put back, and says why",
          r.returncode != 0 and "V20" in r.stderr and "no_such_v1" in r.stderr
          and cli(proj, env, "data", "show", lead1, "--text").stdout == cfg_after, r.stderr[-400:])  # fmt: skip
    for target, why in ((f"{run}/run.json", "written by evh run create"), ("datasets/tickets_v1.json", "written by the dataset-* commands"),
                        ("../config.yaml", "outside the project's data"), ("systems/x.py", "code")):  # fmt: skip
        r = cli(proj, env, "data", "set", target, "--file", "-", stdin="x: 1\n")
        check(
            f"{store}: data-put refuses {target}",
            r.returncode != 0 and "ERROR (not-allowed)" in r.stderr and why in r.stderr,
            r.stderr[-200:],
        )


def _server_checks(store: str, proj: Path, env: dict, goal: str, run: str) -> None:
    """The server: no Configure page or routes, data/ served safely, requests at once."""
    # The Configure page is retired (PRD-017 decision 4): no page, no scripts, no /api/data route in either store;
    # what the server still does with the data tree is checked here.
    check(f"{store}: the catalog has no Configure page or scripts",
          not (proj / ".build/catalog/data.html").exists() and not (proj / ".build/catalog/assets/data.js").exists()
          and ">Configure<" not in (proj / ".build/catalog/index.html").read_text(encoding="utf-8"))  # fmt: skip
    p, port = serve(proj, env)
    try:
        gone = [
            http(port, "GET", "/api/data/store")[0],
            http(port, "PUT", "/api/data/form?path=" + goal, "{}", W)[0],
            http(port, "DELETE", "/api/data/file?path=" + goal, None, W)[0],
        ]
        check(f"{store}: the Configure page's routes are gone: a read, a save and a delete are 404, the goal kept",
              gone == [404, 404, 404] and cli(proj, env, "data", "show", goal).returncode == 0, gone)  # fmt: skip
        page_url = f"http://127.0.0.1:{port}/data/sources/page.html"
        with urllib.request.urlopen(page_url, timeout=30) as resp:  # nosec B310 - the test's own server
            csp, sniff = (
                resp.headers.get("Content-Security-Policy"),
                resp.headers.get("X-Content-Type-Options"),
            )
        check(f"{store}: an .html under data/ is served sandboxed (an origin of its own) and nosniff",
              csp == "sandbox" and sniff == "nosniff", (csp, sniff))  # fmt: skip
        code, _b = http(port, "GET", "/api/health", host="evil.example")
        check(f"{store}: another Host is refused (DNS rebinding)", code == 403, code)
        code, _b = http(port, "GET", "/data/..%2Fconfig.yaml")
        check(f"{store}: a path outside data/ is refused", code in (403, 404), code)
        # The inspector asks in parallel, and in the SQLite store the server answers on threads sharing one
        # database connection: an unlocked connection killed the server (2026-11-06).
        from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

        routes = [
            "/api/health",
            f"/data/{goal}",
            "/api/compare?runs=" + run,
            f"/data/{run}/run.json",
        ] * 20
        with ThreadPoolExecutor(max_workers=16) as pool:
            got = list(pool.map(lambda rt: (rt, *http(port, "GET", rt)), routes))
        codes = [c for _rt, c, _b in got]
        odd = next(((rt, c, str(b)[:300]) for rt, c, b in got if c != 200), None)
        alive = http(port, "GET", "/api/health")[0]
        check(f"{store}: {len(routes)} requests at once all answered, the server still up",
              codes == [200] * len(routes) and alive == 200, (sorted(set(codes)), odd, odd and (proj / "serve.log").read_text(encoding="utf-8")[-1800:]))  # fmt: skip
    finally:
        os.killpg(p.pid, 15)
        p.wait(timeout=30)


def run_case(store: str) -> None:
    proj, env = setup(store)
    try:
        data = proj / "data"
        goal = "goals/tickets_summary.yaml"
        before, run = _listing_checks(store, proj, env, goal)
        _table_row_checks(store, proj, env, run)

        _save_checks(store, proj, env, goal, before)
        _field_checks(store, proj, env, run)

        _server_checks(store, proj, env, goal, run)
        if store == "sqlite":
            check(f"{store}: everything above stayed in the database (nothing under data/ on disk)",
                  sorted(x.name for x in data.iterdir()) == ["project.sqlite"] or all(x.name.startswith("project.sqlite") for x in data.iterdir()),
                  sorted(x.name for x in data.iterdir()))  # fmt: skip
        _delete_checks(store, proj, env, run)
    finally:
        shutil.rmtree(proj, ignore_errors=True)


def public_case() -> None:
    """A public server answers no /api/data call, a write least of all."""
    proj, env = setup("sqlite")
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        log = proj / "public.log"
        with open(log, "w", encoding="utf-8") as fh:
            p = subprocess.Popen([sys.executable, "-m", "evaluation_harness", "catalog", "serve", "--port", str(port),
                                  "--public", f"127.0.0.1:{port}"], cwd=proj, env=env, stdout=fh,
                                 stderr=subprocess.STDOUT, start_new_session=True)  # fmt: skip
        try:
            for _ in range(150):
                try:
                    code, _b = http(port, "GET", "/api/health", host=f"127.0.0.1:{port}")
                    if code == 200:
                        break
                except urllib.error.URLError:
                    pass  # not up yet
                if p.poll() is not None:
                    raise SystemExit(f"catalog-serve --public exited:\n{log.read_text(encoding='utf-8')}")
                time.sleep(0.1)
            code, _b = http(port, "GET", "/api/data/store")
            check("public: GET /api/data/store is 404", code == 404, code)
            code, _b = http(port, "PUT", "/api/data/form?path=goals/tickets_summary.yaml", "{}", W)
            check("public: PUT form is 404", code == 404, code)
            code, _b = http(port, "DELETE", "/api/data/file?path=goals/tickets_summary.yaml", None, W)
            r = subprocess.run([sys.executable, "-m", "evaluation_harness", "data", "show", "goals/tickets_summary.yaml"],
                               cwd=proj, env=env, capture_output=True, text=True, check=False, encoding="utf-8")  # fmt: skip
            check("public: DELETE is 404, the goal untouched", code == 404 and r.returncode == 0, code)
        finally:
            os.killpg(p.pid, 15)
            p.wait(timeout=30)
    finally:
        shutil.rmtree(proj, ignore_errors=True)


if __name__ == "__main__":
    for store in ("files", "sqlite"):
        run_case(store)
    public_case()
    from evaluation_harness import _data_page

    check(
        "no data folder is said to be written by a script a `pip install` does not ship (tools/ stays in the repository), "
        "scenario 080b N13",
        not [k for k, (_name, writer) in _data_page.WRITERS.items() if "tools/" in writer],
        {k: w for k, (_n, w) in _data_page.WRITERS.items() if "tools/" in w},
    )
    sys.exit(summary())
