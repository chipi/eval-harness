#!/usr/bin/env python3
"""Every reader says the same of a fact: the CLI, the API, the MCP reads, the catalog export, the inspector (RFC-041, PLAN
0.8.1 R3).

    EVAL_STORE=files  python tests/test_reader_agreement.py
    EVAL_STORE=sqlite python tests/test_reader_agreement.py

Why: each reader was tested alone, so a fact that two of them work out apart (the direction of a measure, the runs of an
arm, the baseline of a goal) was right in each test and wrong between them (SLIP_ANALYSIS_0.8.1 section 3, six of the ten
bugs). Here five projects (the tutorial's, R2's three look-alikes of the beta projects, and a 0.7 repeat set that was re-scored)
are built in the store EVAL_STORE names, and each reader is asked for the facts it states:

  - the value, the items behind it, the direction word, for every (arm, metric);
  - for every arm: its run ids, their number, its latest run, the reference it is read against, its cost state (unknown,
    zero or an amount);
  - for every goal on a dataset: the baseline (the run and the arm); for a dataset: whether its text is shown publicly;
  - for every arm of a goal: why it is out on the goal's limits (an axis limit, `limit: baseline` by the mean or by the paired
    test), none when it is within: the goal's leaderboard and page, and a round's evidence, which read `axes.decide`;
  - for every arm `arm-list` lists: that `arm-show` shows it. A refusal is a disagreement, not "unavailable": an arm
    a reader lists and refuses is no arm (the 0.8.0 dump named arms by their label, `rescored 3d3a6afd, repeats`, where
    the id is its slug, `rescored-3d3a6afd-repeats`).

The readers: `evh <command> --json` (tools/facts_dump.py, the dumper the beta projects run), the same commands through
the API of `evh catalog serve` (local, and `--public` for the public flag), through the MCP server's read operations
in a process of its own, the catalog export's pages (their `data-v` and `data-key` attributes, and the words a page
says where it has no attribute: a metric's `better`, an arm's `scored against`, a dataset's baseline sentence) and the
inspector's /api/compare. A fact is compared among the readers that give it; a matrix says which reader gives which.

Then it must bite: a reader made to work a fact out itself (`_reader_stubs.py`: the catalog's direction from the name
table; the runs of an arm with the other references' runs averaged in; a round's evidence that knows no axis limit) is run
in its place, and the check must fail,
naming that reader and that fact.

`KNOWN` lists a disagreement found here and not yet fixed, with where it is (an entry that no longer reproduces fails: remove it).
"""

import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _cli  # noqa: E402
import _serve  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

_spec = importlib.util.spec_from_file_location("facts_dump", HARNESS / "tools" / "facts_dump.py")
assert _spec and _spec.loader
FD = importlib.util.module_from_spec(_spec)
sys.modules["facts_dump"] = FD
_spec.loader.exec_module(FD)

PROC = HERE / "_reader_proc.py"
CLI = HARNESS / "scripts" / "cli.py"
STORE = os.environ.get("EVAL_STORE", "").strip() or "files"
LIMITS = ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF", "EVAL_GOALS_DIR", "EVH_PUBLIC")
KINDS = list(FD.KINDS)
BUILDERS = ("tutorial", "imported", "fleet", "bakeoff", "rescored", "scorers")
PROJECTS: list[Path] = []
SPENT: dict[str, dict[str, float]] = {}
FactMap = dict[tuple, Any]

#: Disagreements this test found that are not fixed yet: (project, fact, key, the readers that differ) -> where it is.
#: The check reproduces each one and fails when it no longer does.
KNOWN: dict[tuple[str, str, tuple, frozenset], str] = {}


#: A project that exists already, read by every reader on a copy of it (`make reader-agreement-repo`): EVH_AGREE_PROJECT is
#: its root (the folder holding config.yaml and data/); EVH_AGREE_INSPECT_ARMS the arms of a dataset the inspector is asked
#: about (default 4: each call tests every pair).
EXISTING = os.environ.get("EVH_AGREE_PROJECT", "").strip()
EXISTING_NAME = Path(EXISTING).resolve().name or "project" if EXISTING else ""
INSPECT_ARMS = int(os.environ.get("EVH_AGREE_INSPECT_ARMS", "4"))
#: What a project is made of that the readers read: its settings and its data (the rest of a checkout is code).
PROJECT_PARTS = ("config.yaml", "data", "adapter.py", "prompts", ".env.example")


def copy_project(src: Path, dst: Path) -> None:
    """A copy of the project's own files (PROJECT_PARTS) in `dst`: the readers run on the copy, so nothing is written to the
    project (a catalog build, a server's token and a cache all write)."""
    for part in PROJECT_PARTS:
        if (src / part).is_dir():
            shutil.copytree(src / part, dst / part, symlinks=True, dirs_exist_ok=True)
        elif (src / part).is_file():
            shutil.copy2(src / part, dst / part)


class Project:
    """A project built by `_reader_proc.py build` in a process of its own."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.proj = Path(tempfile.mkdtemp(prefix=f"evh-agree-{name}-"))
        PROJECTS.append(self.proj)
        if name == EXISTING_NAME:
            self.env = dict(os.environ, EVAL_HOME=str(self.proj), EVH_ACTOR="person:fixture")
            for k in LIMITS:
                self.env.pop(k, None)
            t = time.time()
            copy_project(Path(EXISTING), self.proj)
            SPENT[name] = {"build": time.time() - t}
            return
        self.env = dict(os.environ, EVAL_HOME=str(self.proj), EVH_ACTOR="person:fixture")
        for k in LIMITS:
            self.env.pop(k, None)
        t = time.time()
        r = subprocess.run(  # nosec B603 - this interpreter and the test's own helper
            [sys.executable, str(PROC), "build", name, str(self.proj)],
            cwd=self.proj, env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=1800, check=False, encoding="utf-8",
        )  # fmt: skip
        if r.returncode != 0:
            raise RuntimeError(f"building {name} failed: {(r.stdout + r.stderr)[-800:]}")
        SPENT[name] = {"build": time.time() - t}

    @property
    def evh(self) -> str:
        return f"{sys.executable} {CLI}"


# ── readers: results as facts ────────────────────────────────────────────────────────────────────────────────────────
def prefixed(prefix: str, c: Any) -> tuple[dict[str, FactMap], dict[str, list[str]]]:
    return (
        {f"{prefix}:{r}": d for r, d in c.facts.items()},
        {f"{prefix}:{r}": w for r, w in c.why.items()},
    )


def cli_reader(
    p: Project, evh: str | None = None, only: set[str] | None = None, session: _cli.Session | None = None
) -> Any:
    """The CLI's answers. Each is `evh <op> --json` asked of one process (`session`, or one of this call's own), not of a
    new one each: what is under test is what the command says, and a start of the interpreter was most of what it cost."""
    if evh is not None:
        return FD.collect(FD.Cli(evh, str(p.proj), p.env).read, jobs=6, only=only)
    own = session or _cli.Session(p.proj, p.env)
    try:
        return FD.collect(FD.Cli(p.evh, str(p.proj), p.env, session=own).read, jobs=1, only=only)
    finally:
        if session is None:
            own.close()


class Http:
    """GET <route> of an op, as the API serves it: a local server with its token, or a public one by its host name."""

    def __init__(self, port: int, token: str | None, host: str) -> None:
        self.port, self.token, self.host = port, token, host

    def get(self, path: str) -> tuple[int, Any]:
        h = {"Host": self.host, **({"Authorization": f"Bearer {self.token}"} if self.token else {})}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=h)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:  # noqa: S310 - this test's own server  # nosec B310
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode()
            try:
                return exc.code, json.loads(body)
            except ValueError:
                return exc.code, {"error": body[:200]}

    def read(self, op: str, public: bool = False, **params: Any) -> dict[str, Any]:
        from evaluation_harness.ops import OPS  # noqa: PLC0415

        spec = OPS[op]
        parts = spec.path_params()
        route = spec.route
        for k in parts:
            route = route.replace("{" + k + "}", urllib.parse.quote(str(params[k]), safe=""))
        query = urllib.parse.urlencode({k: v for k, v in params.items() if k not in parts})
        status, body = self.get(f"/api/v1{route}" + (f"?{query}" if query else ""))
        if status != 200:
            raise FD.Unavailable(f"{op}: HTTP {status}: {str(body.get('error'))[:160]}")
        return dict(body["result"])


def api_reader(p: Project) -> Any:
    """The commands through a local `evh catalog serve`, the public flag through one started `--public`."""
    srv, port, _out = _serve.start(p.proj, p.env)
    srv2, port2, _out2 = _serve.start(p.proj, p.env, "--public", "a.example", "--rate", "1000000")
    try:
        tok_file = p.proj / ".build" / "api-token"
        local = Http(
            port,
            tok_file.read_text(encoding="utf-8").strip() if tok_file.exists() else None,
            f"127.0.0.1:{port}",
        )
        shown = Http(port2, None, "a.example")

        def read(op: str, public: bool = False, **params: Any) -> dict[str, Any]:
            return (shown if public else local).read(op, **params)

        return FD.collect(read, jobs=1)
    finally:
        for s in (srv, srv2):
            s.terminate()
        for s in (srv, srv2):
            try:
                s.wait(15)
            except subprocess.TimeoutExpired:
                s.kill()


def api_inspector(p: Project, cli_facts: FactMap) -> tuple[dict[str, FactMap], dict[str, list[str]]]:
    """`GET /api/compare` of up to four arms of each dataset, one call per metric: the inspector's own derivation."""
    srv, port, _out = _serve.start(p.proj, p.env)
    try:
        tok_file = p.proj / ".build" / "api-token"
        api = Http(
            port,
            tok_file.read_text(encoding="utf-8").strip() if tok_file.exists() else None,
            f"127.0.0.1:{port}",
        )
        arms: dict[str, list[str]] = {}
        for (kind, key), v in sorted(cli_facts.items()):
            if kind == "arms":
                arms.setdefault(key[0], []).extend(v)
        out: dict[str, FactMap] = {}
        why: list[str] = []
        for ds, ids in sorted(arms.items()):
            pick = sorted(set(ids))[:INSPECT_ARMS]
            names: list[str] = []
            first = True
            while first or names:
                metric = names.pop(0) if names else ""
                status, body = api.get(
                    "/api/compare?"
                    + urllib.parse.urlencode(
                        {"runs": ",".join(pick), **({"metric": metric} if metric else {})}
                    )
                )
                if status != 200 or "metrics" not in body:
                    why.append(f"/api/compare {ds}: HTTP {status}: {str(body.get('error'))[:120]}")
                    break
                d = out.setdefault("inspector:compare", {})
                if first:
                    names = [m["name"] for m in body["metrics"]]
                    first = False
                    for m in body["metrics"]:
                        w = (
                            "neutral"
                            if m.get("neutral")
                            else "lower"
                            if m.get("lower_is_better")
                            else "higher"
                        )
                        d[("direction", (ds, m["name"]))] = w
                    for a in body.get("arms") or []:
                        d[("reference", (a["id"],))] = FD.ref(a.get("reference"))
                        d[("n_runs", (a["id"],))] = a.get("runs")
                    continue
                m = body.get("metric") or metric
                base = body.get("baseline")
                if isinstance(body.get("conditions"), dict):
                    said = any("different scorers" in w for w in body["conditions"].get("warnings") or [])
                    d[("one_scorer", (ds, ",".join(pick)))] = "different" if said else "one"
                for r in body.get("rows") or []:
                    d[("value", (r["arm"], m))] = r["mean"]
                    d[("n_items", (r["arm"], m))] = r["n"]
                    if base and r.get("baseline_mean") is not None:
                        d[("value", (base, m))] = r["baseline_mean"]
        return out, ({"inspector:compare": why} if why else {})
    finally:
        srv.terminate()
        try:
            srv.wait(15)
        except subprocess.TimeoutExpired:
            srv.kill()


def mcp_reader(p: Project, stub: str | None = None) -> Any:
    out = p.proj / "mcp-facts.json"
    r = subprocess.run(  # nosec B603 - this interpreter and the test's own helper
        [sys.executable, str(PROC), "mcp", str(out), *(["--stub", stub] if stub else [])],
        cwd=p.proj, env=p.env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900, check=False, encoding="utf-8",
    )  # fmt: skip
    if r.returncode != 0:
        raise RuntimeError(f"the MCP reader failed: {(r.stdout + r.stderr)[-600:]}")
    doc = json.loads(out.read_text(encoding="utf-8"))
    return (
        {f"mcp:{rd}": {(k, tuple(key)): v for k, key, v in facts} for rd, facts in doc["facts"].items()},
        {f"mcp:{rd}": w for rd, w in doc["why"].items()},
    )


# ── the catalog's pages ──────────────────────────────────────────────────────────────────────────────────────────────
def text(s: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", s.replace("<wbr>", ""))).strip())


def dv(cell: str) -> float | str | None:
    m = re.search(r'data-v="([^"]*)"', cell)
    if not m:
        return None
    try:
        v = float(m.group(1))
        return int(v) if v.is_integer() and "." not in m.group(1) else v
    except ValueError:
        return m.group(1)


def cost_cell(cell: str) -> str:
    """A cost cell's state as the page shows it: `$0` is a zero, `$x` an amount; a cell with no dollar in it (`—`, or the
    tokens alone, `63 tok`, which is what a page shows of a run whose cost was not recorded) is unknown."""
    m = re.search(r"\$\s*([0-9][0-9.,]*)", text(cell))
    if not m:
        return "unknown"
    return "zero" if float(m.group(1).replace(",", "")) == 0 else "amount"


def tables(h: str) -> list[tuple[str, int, list[str], list[tuple[str, list[str]]]]]:
    """(id, where it starts, its headers, its rows as (the tr's attributes, the cells' html)) of every table with an id."""
    out = []
    for m in re.finditer(r'<table id="([^"]+)"[^>]*>(.*?)</table>', h, re.S):
        body = m.group(2)
        heads = [text(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", body, re.S)]
        rows = [
            (attrs, re.findall(r"<td[^>]*>(.*?)</td>", inner, re.S))
            for attrs, inner in re.findall(r"<tr([^>]*)>(.*?)</tr>", body, re.S)
            if "<td" in inner
        ]
        out.append((m.group(1), m.start(), heads, rows))
    return out


def attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'{name}="([^"]*)"', attrs)
    return html.unescape(m.group(1)) if m else None


def kv(h: str) -> dict[str, str]:
    return {text(k): v for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", h, re.S)}


def better_on(says: str, dataset: str) -> str | None:
    """The word a metric page's `better` line gives for one dataset: a single word is every dataset's, and a measure that
    goes both ways says `higher on a, b; neutral on c` (visible text: the page has no attribute for it)."""
    if FD.word(says) in ("lower", "higher", "neutral") and " on " not in says:
        return FD.word(says)
    for part in says.split(";"):
        m = re.match(r"\s*(lower|higher|neutral) on (.*)$", part)
        if m and dataset in [x.strip() for x in m.group(2).split(",")]:
            return m.group(1)
    return None


def _arm_facts(put: Callable[[str, str, tuple, Any], None], arm: str, facts: dict[str, str]) -> str:
    """What an arm page's definition list states of its arm; returns the arm's dataset."""
    ds = text(facts.get("dataset", ""))
    put("arm page", "arms", (ds,), [arm])
    sa = facts.get("scored against", "")
    link = re.search(r'<a class="cell-link" href="\.\./r/[^"]*">(.*?)</a>', sa, re.S)
    said = text(sa)
    put(
        "arm page",
        "reference",
        (arm,),
        FD.ref(text(link.group(1)))
        if link
        else None
        if said.startswith("judge ")
        else FD.ref(None if said.startswith("nothing") else said),
    )
    if "runs" in facts:
        put("arm page", "n_runs", (arm,), int(text(facts["runs"])))
    if "last run" in facts:
        put("arm page", "latest_day", (arm,), text(facts["last run"])[:10])
    if "cost per item" in facts:
        put("arm page", "cost_state", (arm,), cost_cell(facts["cost per item"]))
    cond = {k: text(v) for k, v in facts.items() if k.startswith(("served.", "scorer."))}
    put("arm page", "served", (arm,), FD.served_text(cond))
    put("arm page", "scorer", (arm,), FD.scorer_text(cond))
    system = arm.rsplit("/", 1)[-1]
    lineage_says = text(facts.get("lineage", ""))
    parent = re.match(r"parent (\S+?); changed: (.*?) \(", lineage_says)
    put("arm page", "parent", (system,), parent.group(1) if parent else "none")
    if parent:
        names = parent.group(2)
        put(
            "arm page",
            "changed",
            (ds, system),
            "not shown"
            if names.startswith("not shown")
            else re.findall(r"(?:^|, )(instrument|data|deployment|settings)(?=:|,|$)", names),
        )
    return ds


def _arm_table_facts(put: Callable[[str, str, tuple, Any], None], arm: str, ds: str, h: str) -> None:
    """What an arm page's metrics and runs tables state."""
    for tid, _at, _heads, rows in tables(h):
        if tid == "armmetrics":
            for _a, cells in rows:
                name = text(cells[0])
                put("arm metrics", "value", (arm, name), dv(cells[1]))
                put("arm metrics", "n_items", (arm, name), dv(cells[2]))
                put("arm metrics", "direction", (ds, name), FD.word(text(cells[3])))
                put(
                    "arm metrics",
                    "added",
                    (arm, name),
                    "added" if "· added" in text(cells[3]) else "scored",
                )
                if name == "cost_usd":
                    put("arm metrics", "cost_state", (arm,), cost_cell(cells[1]))
        if tid == "armruns":
            made = [(dv(c[1]) or "", text(c[0])) for _a, c in rows]
            put("arm page", "runs", (arm,), sorted(r for _m, r in made))
            put("arm page", "latest", (arm,), max(made)[1] if made else None)


def _arms_index_facts(put: Callable[[str, str, tuple, Any], None], out: Path) -> None:
    """What the arms index states of each arm."""
    idx = out / "arms.html"
    if idx.exists():
        h = idx.read_text(encoding="utf-8")
        for tid, _at, heads, rows in tables(h):
            if tid != "arms":
                continue
            col = {name: i for i, name in enumerate(heads)}
            for a, cells in rows:
                row_arm, row_ds = attr(a, "data-key"), attr(a, "data-dataset")
                if row_arm is None or row_ds is None:
                    continue
                put("arms index", "arms", (row_ds,), [row_arm])
                against = re.search(r" against (.+?) · ", attr(a, "data-set") or "")
                put("arms index", "reference", (row_arm,), FD.ref(against.group(1)) if against else None)
                cell = cells[col["deciding measure"]]
                v = re.search(r'<span data-v="([^"]*)"[^>]*data-better="([^"]*)"', cell)
                label = re.search(r'<a class="cell-link"[^>]*>(.*?)</a>', cell, re.S)
                if v and label:
                    put("arms index", "value", (row_arm, text(label.group(1))), float(v.group(1)))
                    put("arms index", "direction", (row_ds, text(label.group(1))), v.group(2))
                put("arms index", "n_runs", (row_arm,), dv(cells[col["repeats"]]))
                put("arms index", "cost_state", (row_arm,), cost_cell(cells[col["cost / item"]]))


def _metric_page_facts(
    put: Callable[[str, str, tuple, Any], None], out: Path, by_file: dict[str, str]
) -> None:
    """What each metric's page states, per dataset and arm."""
    for page in sorted((out / "m").glob("*.html")) if (out / "m").is_dir() else []:
        h = page.read_text(encoding="utf-8")
        title = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
        if title is None:  # a page of the metric's rows that continues another
            continue
        name = text(title.group(1))
        better = text(kv(h).get("better", ""))
        marks = [
            (m.start(), text(m.group(1)))
            for m in re.finditer(r'<span class="num">\d+</span>on ([^<]+)</h2>', h)
        ]
        for tid, at, _heads, rows in tables(h):
            if not re.match(r"on\d+$", tid):
                continue
            ds = [d for s, d in marks if s < at][-1]
            put("metric page", "direction", (ds, name), better_on(better, ds))
            for _a, cells in rows:
                href = re.search(r'href="\.\./a/([^"]+)\.html"', cells[0])
                arm = by_file.get(href.group(1)) if href else None
                if not arm:
                    continue
                put("metric page", "value", (arm, name), dv(cells[1]))
                put("metric page", "n_items", (arm, name), dv(cells[2]))
                ref_link = re.search(
                    r'<a class="cell-link" href="\.\./r/[^"]*">(.*?)</a>', cells[3], re.S
                )  # a judge is no reference
                put("metric page", "reference", (arm,), FD.ref(text(ref_link.group(1))) if ref_link else None)


def _dataset_page_facts(
    put: Callable[[str, str, tuple, Any], None], out: Path, by_file: dict[str, str]
) -> None:
    """Each goal's baseline as a dataset's page words it, and whether the dataset is selection only."""
    for page in sorted((out / "d").glob("*.html")) if (out / "d").is_dir() else []:
        h = page.read_text(encoding="utf-8")
        title = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
        if title is None:  # `<dataset>~items-2.html`: the next page of a dataset's items
            continue
        ds = text(title.group(1))
        for goal, href in re.findall(
            r"([\w.-]+)&#x27;s baseline, version \d+, promoted [^<]*</p>\s*<p class=\"lead\">\s*<b>\s*<a [^>]*href=\"\.\./a/([^\"]+)\.html\"",
            h,
        ):
            put("dataset page", "baseline_arm", (ds, goal), by_file.get(href))
        put("dataset page", "selection_only", (ds,), "selection only: not evidence" in h)


def _goal_answer_facts(
    put: Callable[[str, str, tuple, Any], None],
    goal: str,
    h: str,
    by_file: dict[str, str],
    got: dict[str, FactMap],
) -> None:
    """What a goal page's answer tables state: the baseline, the values and who is out."""
    dsm = [(m.start(), m.group(1)) for m in re.finditer(r'href="\.\./d/([^"]+)\.html"', h)]
    for tid, at, heads, rows in tables(h):
        if not tid.startswith("ans"):
            continue
        ds = [d for s, d in dsm if s < at][-1]
        measure = next((x[5:] for x in heads if x.startswith("mean ")), None)
        for _a, cells in rows:
            href = re.search(r'href="\.\./a/([^"]+)\.html"', cells[0])
            arm = by_file.get(href.group(1)) if href else None
            if not arm:
                continue
            if 'class="tag-base"' in cells[0]:  # two arms tagged is two baselines: say so, as `x + y`
                tagged = got.get("catalog:goal page", {}).get(("baseline_arm", (ds, goal)))
                put(
                    "goal page",
                    "baseline_arm",
                    (ds, goal),
                    " + ".join(sorted({*(tagged or "").split(" + "), arm} - {""})),
                )
            if measure:
                put("goal page", "value", (arm, measure), dv(cells[1]))
                put("goal page", "n_items", (arm, measure), dv(cells[2]))
            if "flags" in heads:
                said = text(cells[heads.index("flags")])
                put("goal page", "out", (goal, ds, arm), [] if said == "—" else sorted(said.split("; ")))


def _goal_chart_facts(put: Callable[[str, str, tuple, Any], None], goal: str, h: str) -> None:
    """The progression chart's numbers on a goal page: each arm in play's mark, and its guard reasons."""
    # the progression chart's numbers, folded under its drawing: each arm in play's mark, and its guard reasons
    why_out: dict[tuple[str, str, str, str], set[str]] = {}
    for tid, _at, heads, rows in tables(h):
        if not tid.startswith("chart-progression-"):
            continue
        col = {name: i for i, name in enumerate(heads)}
        for _a, cells in rows:
            shown = {name: text(cells[i]) for name, i in col.items()}
            if shown["kind"] != "arm" or shown["retired"] == "true":
                continue
            if shown["panel"] == "quality":
                put(
                    "goal page",
                    "mark",
                    (goal, shown["round"], shown["arm"]),
                    "none" if shown["mark"] == "—" else shown["mark"],
                )
            else:
                got_out = why_out.setdefault(
                    (shown["dataset"], shown["round"], shown["arm"], shown["status"]), set()
                )
                got_out.update(w for w in ("" if shown["out"] == "—" else shown["out"]).split("; ") if w)
    for (ds, rnd, arm, status), reasons in why_out.items():
        put("goal page", "out", FD.out_key(goal, ds, arm, rnd, status), sorted(reasons))


def catalog_facts(out: Path) -> tuple[dict[str, FactMap], dict[str, list[str]]]:
    """What the export's pages state, from their attributes (`data-key`, `data-v`, `data-g`, `data-better`, the
    arm page's `inspect.html?runs=` link) and, where a page has none, the words it says: an arm's `scored against` and `last
    run`, a metric's `better`, a dataset's `<goal>'s baseline, version N` sentence. A goal's baseline is the row a goal
    page tags `baseline`."""
    got: dict[str, FactMap] = {}
    why: dict[str, list[str]] = {}

    def put(reader: str, kind: str, key: tuple, value: Any) -> None:
        if value is None:
            return
        d = got.setdefault(f"catalog:{reader}", {})
        d[(kind, key)] = sorted({*d.get((kind, key), ()), *value}) if kind == "arms" else value

    by_file: dict[str, str] = {}
    arm_pages = sorted((out / "a").glob("*.html")) if (out / "a").is_dir() else []
    pages = {p: p.read_text(encoding="utf-8") for p in arm_pages}
    for p, h in pages.items():
        m = re.search(r'inspect\.html\?runs=([^"&,]+)', h)
        if m:
            by_file[p.stem] = urllib.parse.unquote(html.unescape(m.group(1)))
    if not arm_pages:
        why.setdefault("catalog:arm page", []).append("the export has no arm pages")
    for p, h in pages.items():
        arm = by_file.get(p.stem)
        if not arm:
            why.setdefault("catalog:arm page", []).append(f"{p.name}: no inspect link to name its arm")
            continue
        ds = _arm_facts(put, arm, kv(h))
        _arm_table_facts(put, arm, ds, h)

    _arms_index_facts(put, out)

    _metric_page_facts(put, out, by_file)

    _dataset_page_facts(put, out, by_file)

    for page in sorted((out / "g").glob("*.html")) if (out / "g").is_dir() else []:
        h = page.read_text(encoding="utf-8")
        goal = page.stem
        left = re.search(r"left out: (\d+) dataset\(s\) for selection only", h)
        put("goal page", "left_out", (goal,), int(left.group(1)) if left else 0)
        _goal_answer_facts(put, goal, h, by_file, got)
        _goal_chart_facts(put, goal, h)
    return got, why


def catalog_reader(p: Project, stub: str | None = None) -> tuple[dict[str, FactMap], dict[str, list[str]]]:
    out = p.proj / "catalog-export"
    shutil.rmtree(out, ignore_errors=True)
    cmd = (
        [
            sys.executable,
            str(PROC),
            "evh",
            *(["--stub", stub] if stub else []),
            "--",
            "catalog",
            "build",
            "--out",
            str(out),
        ]
        if stub
        else [sys.executable, str(CLI), "catalog", "build", "--out", str(out)]
    )
    r = subprocess.run(  # nosec B603 - this interpreter and the harness's own command
        cmd,
        cwd=p.proj,
        env=p.env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=900,
        check=False,
        encoding="utf-8",
    )
    if r.returncode != 0:
        raise RuntimeError(f"catalog --out failed: {(r.stdout + r.stderr)[-600:]}")
    return catalog_facts(out)


# ── the whole of one project ─────────────────────────────────────────────────────────────────────────────────────────
def gather(p: Project) -> tuple[dict[str, FactMap], dict[str, list[str]]]:
    facts: dict[str, FactMap] = {}
    why: dict[str, list[str]] = {}
    marks: dict[str, float] = {}

    def add(got: tuple[dict[str, FactMap], dict[str, list[str]]]) -> None:
        facts.update(got[0])
        why.update(got[1])

    t = time.time()
    c = cli_reader(p)
    add(prefixed("cli", c))
    marks["cli"] = time.time() - t
    t = time.time()
    c2 = api_reader(p)
    add(prefixed("api", c2))
    marks["api"] = time.time() - t
    t = time.time()
    add(mcp_reader(p))
    marks["mcp"] = time.time() - t
    t = time.time()
    add(catalog_reader(p))
    marks["catalog"] = time.time() - t
    t = time.time()
    insp, insp_why = api_inspector(p, {k: v for d in c.facts.values() for k, v in d.items()})
    facts.update(insp)
    why.update(insp_why)
    marks["inspector"] = time.time() - t
    SPENT[p.name].update(marks)
    return facts, why


# ── agreement and the matrix ─────────────────────────────────────────────────────────────────────────────────────────
def compare(facts: dict[str, FactMap]) -> list[dict[str, Any]]:
    return list(FD.disagreements(facts))


def matrix(per_project: dict[str, dict[str, FactMap]]) -> list[str]:
    readers = sorted({r for f in per_project.values() for r in f})
    gives: dict[str, dict[str, int]] = {r: dict.fromkeys(KINDS, 0) for r in readers}
    for f in per_project.values():
        for r, d in f.items():
            for kind, _key in d:
                gives[r][kind] += 1
    short = {
        "arms": "arms", "ranked": "ranked", "superseded_by": "superseded", "value": "value", "n_items": "items", "direction": "dir", "runs": "runs", "n_runs": "n_runs",
        "latest": "latest", "latest_day": "l_day", "reference": "ref", "cost_state": "cost", "baseline_run": "b_run",
        "baseline_arm": "b_arm", "public": "public", "selection_only": "select", "left_out": "left", "out": "out", "mark": "mark",
        "parent": "parent", "changed": "changed", "added": "added", "served": "served", "scorer": "scorer", "one_scorer": "1scorer",
    }  # fmt: skip
    w = max(len(r) for r in readers)
    lines = [f"  {'reader':<{w}}  " + " ".join(f"{short[k]:>7}" for k in KINDS)]
    for r in readers:
        lines.append(f"  {r:<{w}}  " + " ".join(f"{('gives' if gives[r][k] else '-'):>7}" for k in KINDS))
    return lines


def explain(dis: list[dict[str, Any]], n: int = 3) -> str:
    return "; ".join(
        f"{d['fact']} {'/'.join(d['key'])}: " + ", ".join(f"{r}={d['values'][r]!r}" for r in d["readers"])
        for d in dis[:n]
    ) + (f" (+{len(dis) - n} more)" if len(dis) > n else "")


def matches(entry: tuple, d: dict[str, Any]) -> bool:
    _pr, fact, key, readers = entry
    return d["fact"] == fact and tuple(d["key"][: len(key)]) == key and frozenset(d["readers"]) == readers


def assert_agreement(project: str, facts: dict[str, FactMap]) -> None:
    dis = compare(facts)
    open_ = [d for d in dis if not any(e[0] == project and matches(e, d) for e in KNOWN)]
    for kind in KINDS:
        bad = [d for d in open_ if d["fact"] == kind]
        givers = {r for r, d in facts.items() if any(k == kind for k, _ in d)}
        check(f"agree: {project}: {kind} ({len(givers)} readers give it)", not bad, explain(bad))
    listed = {k[1][0]: set(v) for d in facts.values() for k, v in d.items() if k[0] == "arms"}
    stray = [
        (r, ds, sorted(set(v) - listed.get(ds, set()))[:3])
        for r, d in facts.items()
        for (k, (ds,)), v in ((kk, vv) for kk, vv in d.items() if kk[0] == "ranked")
        if set(v) - listed.get(ds, set())
    ]
    check(f"agree: {project}: a leaderboard ranks only arms the arm lists name", not stray, stray[:3])
    for entry, where in KNOWN.items():
        if entry[0] == project:
            check(
                f"known: {project}: {entry[1]} {'/'.join(entry[2])} still differs in {sorted(entry[3])} ({where})",
                any(matches(entry, d) for d in dis),
                "it no longer differs: remove it from KNOWN",
            )


def superseded_ranked(project: str, facts: dict[str, FactMap]) -> None:
    """Wherever arm-list says an arm is `superseded_by` its re-score, the leaderboard ranks the re-score and leaves the
    superseded arm out (the goals, the rounds and the catalog read a re-score in its place: RFC-022, `rescore.py`)."""
    n = 0
    for reader in ("cli", "api", "mcp"):
        sup = {
            k[0]: v for (kind, k), v in facts.get(f"{reader}:arm-list", {}).items() if kind == "superseded_by"
        }
        n += len(sup)
        bad = []
        for arm, by in sorted(sup.items()):
            ranked = set(facts.get(f"{reader}:leaderboard", {}).get(("ranked", (arm.split("/")[1],)), ()))
            if by not in ranked or arm in ranked:
                bad.append((arm, by, by in ranked, arm in ranked))
        check(
            f"superseded: {project}: {reader}: the leaderboard ranks the re-score and leaves the superseded arm out",
            not bad,
            bad[:3],
        )
    if project == "rescored":
        check(
            "superseded: rescored: arm-list names a superseded arm (else the check above is vacuous)",
            n > 0,
            n,
        )


def arms_shown(project: str, facts: dict[str, FactMap], why: dict[str, list[str]]) -> None:
    """Every arm `arm-list` lists, `arm-show` shows, through the CLI, the API and the MCP reads: the arm-show answer of an
    arm is its `runs` fact (its `reference` is none for a judged arm). A reader's refusal of a listed arm (`not-found`) is a disagreement, not an arm this evh
    is unable to say."""
    for reader in ("cli", "api", "mcp"):
        listed = {
            a for (kind, _k), v in facts.get(f"{reader}:arm-list", {}).items() if kind == "arms" for a in v
        }
        shown = {key[0] for kind, key in facts.get(f"{reader}:arm-show", {}) if kind == "runs"}
        refused = why.get(f"{reader}:arm-show", [])
        check(
            f"arms: {project}: {reader}: every arm arm-list lists ({len(listed)}) is shown by arm-show",
            bool(listed) and not listed - shown and not refused,
            (sorted(listed - shown)[:3], refused[:2]),
        )


def _hand_limit_checks(project: str, facts: dict[str, FactMap], say: Callable) -> None:
    """The goal's limits known by hand, on the tutorial and the fleet."""
    if project in ("tutorial", "fleet"):

        def outs(goal: str, ds: str, arm: str) -> dict[str, list[str]]:
            return {r: d[("out", (goal, ds, arm))] for r, d in facts.items() if ("out", (goal, ds, arm)) in d}

        if project == "tutorial":
            below, within = (
                outs("tickets_summary", "tk_v1", "runs/tk_v1/s1_v1"),
                outs("tickets_summary", "tk_v1", "rescored-3d3a6afd/tk_v1/s2_v1"),
            )
            check(
                "hand: tutorial: s1 is out on the floor and on the baseline's mean, not on its paired test; the baseline is within; "
                "the CLI, API, MCP and goal page all say so",
                len(below) == 4
                and len(within) == 4
                and all(
                    len(v) == 2 and v[0].startswith("f1_mean below") and v[1].startswith("floor ")
                    for v in below.values()
                )
                and all(v == [] for v in within.values()),
                (below, within),
            )
        else:
            y, x = (
                outs("triage_a", "queue_triage_v1", "runs/queue_triage_v1/arm_y_v1"),
                outs("triage_a", "queue_triage_v1", "runs/queue_triage_v1/arm_x_v1"),
            )
            check(
                "hand: fleet: arm_y is out on the floor and arm_x within it, as the goal's leaderboard, its page and the round's evidence say",
                {r.split(":", 1)[1] for r in y} >= {"goal-leaderboard", "goal page", "round-evidence"}
                and all(v == ["floor 0.201 < limit 0.22"] for v in y.values())
                and all(v == [] for v in x.values()),
                (y, x),
            )
    if project == "fleet":
        guard = "queue_guard_v1"
        shut = {
            r: d[k]
            for r, d in facts.items()
            for k in [("out", ("triage_a", "queue_triage_v1", "runs/queue_triage_v1/arm_y_v1", "r1"))]
            if k in d
        }
        check(
            "hand: fleet: r1 closed before arm_y ran on the guard dataset: its evidence and its progression chart, in the CLI, "
            "API and MCP, say arm_y was not measured on the guard, beside the floor",
            len(shut) >= 4
            and all(
                len(v) == 2
                and v[0].startswith(f"detail not measured on the guard {guard}")
                and v[1] == "floor 0.201 < limit 0.22"
                for v in shut.values()
            ),
            shut,
        )
        check(
            "hand: fleet: the goal's page and r2 read arm_y's run on the guard dataset: within it, out on the floor only",
            all(
                not any("detail" in w for w in v)
                for r, d in facts.items()
                for k, v in d.items()
                if k[0] == "out"
                and k[1][:3] == ("triage_a", "queue_triage_v1", "runs/queue_triage_v1/arm_y_v1")
                and len(k[1]) == 3
            ),
            None,
        )
        check(
            "hand: fleet: the repeat that joined makes arm_x three runs",
            say("n_runs", "runs/queue_triage_v1/arm_x_v1") == 3,
            say("n_runs", "runs/queue_triage_v1/arm_x_v1"),
        )
        check(
            "hand: fleet: the changed-setting repeat is its own arm",
            say("n_runs", "repeats/queue_triage_v1/arm_y_v1") == 1,
            None,
        )


def _hand_lineage_checks(project: str, facts: dict[str, FactMap]) -> None:
    """The tutorial's parent, changed settings and added metric, as every reader gives them."""
    if project == "tutorial":

        def said_of(kind: str, *key: str) -> dict[str, Any]:
            return {r: d[(kind, key)] for r, d in facts.items() if (kind, key) in d}

        who = said_of("parent", "s2_v1")
        moved = said_of("changed", "tk_v1", "s2_v1")
        gap = said_of("changed", "tk_hidden_v1", "s2_v1")
        check(
            "hand: tutorial: s2 was made from s1, and s1 has none: every reader of a parent says so, the CLI, API, MCP and the arm page",
            len(who) >= 6
            and set(who.values()) == {"s1_v1"}
            and {*said_of("parent", "s1_v1").values()} == {"none"}
            and any(r.startswith("catalog") for r in who),
            who,
        )
        check(
            "hand: tutorial: what changed from s1 to s2 on tk_v1 is its settings (run-compare's), and on tk_hidden_v1, where s1 never ran, none is shown",
            len(moved) >= 6
            and all(v == ["settings"] for v in moved.values())
            and len(gap) >= 2
            and all(v == "not shown" for v in gap.values()),
            (moved, gap),
        )
        late = "runs/tk_late_v1/s1_v1"
        added = said_of("added", late, "reviewed")
        scored = said_of("added", late, "overlap_f1")
        mean = said_of("value", late, "reviewed")
        kind = said_of("direction", "tk_late_v1", "reviewed")
        check(
            "hand: tutorial: `reviewed` was added to s1's later run on tk_late_v1: the CLI, API, MCP and the arm page say it is added, "
            "give one mean (half the items) and call it neutral; overlap_f1, which the run scored itself, is scored in each",
            len(added) >= 4
            and set(added.values()) == {"added"}
            and any(r.startswith("catalog") for r in added)
            and len(scored) == len(added)
            and set(scored.values()) == {"scored"}
            and len(mean) >= len(added)
            and len(set(mean.values())) == 1
            and 0.4 <= next(iter(mean.values())) <= 0.6
            and set(kind.values()) == {"neutral"},
            (added, scored, mean, kind),
        )


def hand_checks(project: str, facts: dict[str, FactMap]) -> None:
    """Facts known by hand, from the CLI's answer: the agreement above is not agreement on nothing."""
    cli = {fk: v for r, d in facts.items() if r.startswith("cli:arm-show") for fk, v in d.items()}

    def say(kind: str, *key: str) -> Any:
        return cli.get((kind, key))

    if project == "tutorial":
        check(
            "hand: tutorial: s1_v1's two passes are one arm of two runs on tk_v1",
            say("n_runs", "runs/tk_v1/s1_v1") == 2,
            say("n_runs", "runs/tk_v1/s1_v1"),
        )
        check(
            "hand: tutorial: overlap_f1 goes up, cost_usd down, output_words neither",
            (
                say("direction", "tk_v1", "overlap_f1"),
                say("direction", "tk_v1", "cost_usd"),
                say("direction", "tk_v1", "output_words"),
            )
            == ("higher", "lower", "neutral"),
            None,
        )
        check(
            "hand: tutorial: the arm run before its dataset had a reference is read against gold, its latest run's",
            say("reference", "runs/tk_late_v1/s1_v1") == "gold/tk_late_v1"
            and say("n_runs", "runs/tk_late_v1/s1_v1") == 1,
            (say("reference", "runs/tk_late_v1/s1_v1"), say("n_runs", "runs/tk_late_v1/s1_v1")),
        )
        day = ("latest_day", ("runs/tk_hidden_v1/s2_v1",))
        days = {r: d[day] for r, d in facts.items() if day in d}
        check(
            "hand: tutorial: a run re-scored in place is dated by its id on every reader (its created_at was rewritten)",
            len(days) >= 4 and set(days.values()) == {"2026-11-10"},
            days,
        )
        bl = ("baseline_arm", ("tk_v1", "tickets_summary"))
        reads = {r: d[bl] for r, d in facts.items() if bl in d}
        check(
            "hand: tutorial: a baseline that was re-scored is one arm, the re-score's, in every goal reader",
            len(reads) >= 4 and set(reads.values()) == {"rescored-3d3a6afd/tk_v1/s2_v1"},
            reads,
        )
        public = {
            fk[1][0]: v
            for r, d in facts.items()
            if r == "cli:dataset-items"
            for fk, v in d.items()
            if fk[0] == "public"
        }
        check(
            "hand: tutorial: a hidden dataset's text is not public, another's is",
            public == {"tk_v1": True, "tk_late_v1": True, "tk_hidden_v1": False, "tk_sel_v1": True},
            public,
        )
        said = {
            r: {k[1][0]: v for k, v in d.items() if k[0] == "selection_only"}
            for r, d in facts.items()
            if any(k[0] == "selection_only" for k in d)
        }
        check(
            "hand: tutorial: tk_sel_v1 is selection-only and tk_v1 is not, as the CLI, API, MCP and catalog all say",
            len(said) >= 4
            and any(r.startswith("api") for r in said)
            and any(r.startswith("mcp") for r in said)
            and any(r.startswith("catalog") for r in said)
            and all(s.get("tk_sel_v1") is True and s.get("tk_v1", False) is False for s in said.values()),
            said,
        )
        out = {
            r: v
            for r, d in facts.items()
            for k, v in d.items()
            if k[0] == "left_out" and k[1] == ("tickets_summary",)
        }
        check(
            "hand: tutorial: the goal's leaderboard and its page each left one selection dataset out",
            len(out) >= 3 and set(out.values()) == {1},
            out,
        )
    _hand_lineage_checks(project, facts)
    _hand_limit_checks(project, facts, say)
    if project == "bakeoff":
        check(
            "hand: bakeoff: a zero price is zero and no price is unknown",
            (
                say("cost_state", "runs/task_set_small_v1/local_alpha"),
                say("cost_state", "runs/task_set_small_v1/local_delta"),
            )
            == ("zero", "unknown"),
            (
                say("cost_state", "runs/task_set_small_v1/local_alpha"),
                say("cost_state", "runs/task_set_small_v1/local_delta"),
            ),
        )
        check(
            "hand: bakeoff: a declared descriptive kind is neutral, `pass` is higher",
            (say("direction", "task_set_small_v1", "turns"), say("direction", "task_set_small_v1", "pass"))
            == ("neutral", "higher"),
            None,
        )
    if project == "rescored":
        arm = "rescored-3d3a6afd-repeats/tickets_rescored_v1/arm_w_v1"
        check(
            "hand: rescored: the re-scored 0.7 repeat set is one arm of two runs, named by the label's slug",
            say("n_runs", arm) == 2 and say("n_runs", "repeats/tickets_rescored_v1/arm_w_v1") == 2,
            (say("n_runs", arm), say("n_runs", "repeats/tickets_rescored_v1/arm_w_v1")),
        )
    if project == "imported":
        bare = sum(
            1
            for (kind, key), v in cli.items()
            if kind == "reference" and "/meeting_clips_v1/" in key[0] and v == "none"
        )
        check("hand: imported: 64 arms on the big dataset, none with a reference", bare == 64, bare)
    if project == "scorers":
        import _agree_projects as AP  # noqa: PLC0415

        def readers_say(kind: str, *key: str) -> dict[str, Any]:
            return {r: d[(kind, key)] for r, d in facts.items() if (kind, key) in d}

        for ds, arms, one in AP.SCORER_SETS:
            ids = [f"runs/{ds}/{system}" for system, _i, _f in arms]
            scorers = {a: readers_say("scorer", a) for a in ids}
            by_reader = {r: {scorers[a].get(r) for a in ids} for r in scorers[ids[0]]}
            compared = readers_say("one_scorer", ds, ",".join(sorted(ids)))
            check(
                f"hand: scorers: {ds}: every reader of an arm's conditions says its scorer, and the arms are "
                f"{'one scorer' if one else 'two'} (a sha tells scorers apart, the id only where there is no sha)",
                len(scorers[ids[0]]) >= 4
                and all(len(scorers[a]) == len(scorers[ids[0]]) for a in ids)
                and all(len(v) == (1 if one else 2) for v in by_reader.values()),
                scorers,
            )
            check(
                f"hand: scorers: {ds}: the comparison (the CLI, the API, the MCP reads and the inspector's /api/compare) says "
                f"{'one' if one else 'different'} scorers, as the arms' own scorers do",
                len(compared) >= 4
                and set(compared.values()) == {"one" if one else "different"}
                and any(r.startswith("inspector") for r in compared),
                compared,
            )
        served = {a: readers_say("served", a) for a in ("runs/tk_one_v1/s_a", "runs/tk_one_v1/s_b")}
        check(
            "hand: scorers: s_a's run records what served it and s_b's records nothing: the CLI, API, MCP reads and the arm "
            "page say so, and `none` for s_b",
            len(served["runs/tk_one_v1/s_a"]) >= 4
            and set(served["runs/tk_one_v1/s_a"].values()) == {"models: m-a; providers: p-1"}
            and set(served["runs/tk_one_v1/s_b"].values()) == {"none"}
            and any(r.startswith("catalog") for r in served["runs/tk_one_v1/s_a"]),
            served,
        )


def dumper_checks(p: Project) -> None:
    """tools/facts_dump.py as a user runs it: one document, sorted keys, the same twice, each fact naming its command or
    saying why it is unavailable; `--diff` prints old -> new per fact and exits 0."""

    def dump(out: Path) -> subprocess.CompletedProcess:
        return subprocess.run(  # nosec B603 - this interpreter and the tool under test
            [sys.executable, str(HARNESS / "tools" / "facts_dump.py"), "--project", str(p.proj), "--evh", p.evh, "--out", str(out)],
            cwd=p.proj, env=p.env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600, check=False, encoding="utf-8",
        )  # fmt: skip

    a, b = p.proj / "dump-a.json", p.proj / "dump-b.json"
    ra, rb = dump(a), dump(b)
    check(
        "facts_dump: runs, exit 0, twice",
        ra.returncode == 0 and rb.returncode == 0,
        (ra.stderr + rb.stderr)[-400:],
    )
    text_a = a.read_text(encoding="utf-8")
    doc = json.loads(text_a)
    check("facts_dump: the same document twice (stable order)", text_a == b.read_text(encoding="utf-8"))
    check(
        "facts_dump: sorted keys",
        text_a == json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
    )
    check(
        "facts_dump: names its schema, evh version and the project's data format",
        doc.get("schema") == FD.SCHEMA
        and bool(doc.get("evh_version"))
        and isinstance(doc.get("data_format"), int),
        [doc.get(k) for k in ("schema", "evh_version", "data_format")],
    )
    leaves = list(FD.flat(doc["datasets"]))
    sourced = []

    def walk(n: Any) -> None:
        if isinstance(n, dict):
            if ("value" in n or "unavailable" in n) and set(n) <= {"value", "from", "unavailable"}:
                sourced.append(("from" in n) != ("unavailable" in n))
            else:
                for v in n.values():
                    walk(v)

    walk(doc["datasets"])
    check(
        "facts_dump: every fact names the command it came from, or says why it is unavailable",
        bool(sourced) and all(sourced),
        len(leaves),
    )
    arm = next(iter(next(iter(doc["datasets"].values()))["arms"]))
    first = next(iter(doc["datasets"]))
    doc2 = json.loads(text_a)
    doc2["datasets"][first]["arms"][arm]["n_runs"]["value"] = 99
    doc2["evh_version"] = "9.9.9"
    c = p.proj / "dump-c.json"
    c.write_text(json.dumps(doc2), encoding="utf-8")
    same = subprocess.run([sys.executable, str(HARNESS / "tools" / "facts_dump.py"), "--diff", str(a), str(b)], capture_output=True, text=True, check=False, encoding="utf-8")  # fmt: skip # nosec B603
    diff = subprocess.run([sys.executable, str(HARNESS / "tools" / "facts_dump.py"), "--diff", str(a), str(c)], capture_output=True, text=True, check=False, encoding="utf-8")  # fmt: skip # nosec B603
    check(
        "facts_dump --diff: a dump against itself says 0 changed and exits 0",
        same.returncode == 0 and " 0 changed" in same.stdout,
        same.stdout[-300:],
    )
    check(
        "facts_dump --diff: a changed fact is printed old -> new under its fact, and the exit is 0",
        diff.returncode == 0
        and "n_runs (1 changed)" in diff.stdout
        and f"{doc['datasets'][first]['arms'][arm]['n_runs']['value']!r} -> 99" in diff.stdout
        and "9.9.9" in diff.stdout,
        diff.stdout[-400:],
    )


def every_kind_written() -> None:
    """Every kind of fact a reader gives is in the document, so `--diff` sees it change. The dump compared `left_out`,
    `selection_only` and the other 0.9 kinds across readers but wrote none of them (fleet, 2026-12-01)."""
    c = FD.Collected()
    one = {"ds": ("d",), "arm": ("runs/d/s",), "goal": ("g",), "system": ("s",)}
    keys = {
        "value": ("runs/d/s", "m"), "n_items": ("runs/d/s", "m"), "direction": ("d", "m"),
        "baseline_run": ("d", "g"), "baseline_arm": ("d", "g"), "out": ("g", "d", "runs/d/s"),
        "mark": ("g", "r1", "runs/d/s"), "added": ("runs/d/s", "m"), "one_scorer": ("d", "runs/d/s,runs/d/t"),
        "changed": ("d", "s"), "selection_only": one["ds"], "left_out": one["goal"], "parent": one["system"],
        "public": one["ds"], "ranked": one["ds"], "arms": one["ds"],
    }  # fmt: skip
    values = {"arms": ["runs/d/s"], "runs": ["r1"], "value": 0.5, "left_out": 1, "selection_only": True}
    c.add("goal-leaderboard", [(k, keys.get(k, one["arm"]), values.get(k, f"a {k}")) for k in FD.KINDS])
    c.meta.update(evh_version="0.9.0", data_format=7)
    doc = FD.document(c)
    leaves = FD.flat(doc)
    stated = {str(v) for v in leaves.values()}
    missing = sorted(k for k in FD.KINDS if k != "arms" and f"a {k}" not in stated and k not in values)
    check("facts_dump: every kind of fact a reader gives is written in the document", not missing, missing)
    check(
        "facts_dump: selection_only of a dataset and left_out of a goal are in the document",
        doc.get("facts", {}).get("selection_only", {}).get("d", {}).get("value") is True
        and doc.get("facts", {}).get("left_out", {}).get("g", {}).get("value") == 1,
        {k: doc.get("facts", {}).get(k) for k in ("selection_only", "left_out")},
    )
    old = json.loads(json.dumps(doc))
    if "facts" in old:
        old["facts"]["left_out"]["g"]["value"] = 0
    said = FD.diff(old, doc)
    check(
        "facts_dump --diff: a goal's left_out that changed is printed under left_out, naming the goal",
        "left_out (1 changed)" in said and "g: 0 -> 1" in said,
        said[-400:],
    )


def runs_list_states_no_value() -> None:
    """runs-list gives an arm's runs, not its value: the dump takes `value` from the readers that state one. Two runs of
    one arm with different item counts: a mean of the runs' means (0.75) is not the arm's item-pooled mean (arm-show)."""
    runs = [
        {"run_id": "a", "dataset_id": "d", "system_id": "s", "arm": "runs/d/s", "scores": {"m": 1.0}},
        {"run_id": "b", "dataset_id": "d", "system_id": "s", "arm": "runs/d/s", "scores": {"m": 0.5}},
    ]
    got = FD.from_runs_list({"runs": runs}, "")
    check(
        "facts_dump: runs-list states an arm's runs and no value of it (a mean of run means is no arm's mean)",
        any(f[0] == "runs" for f in got) and not any(f[0] == "value" for f in got),
        [f for f in got if f[0] == "value"],
    )
    # The goal page names the re-score most of a group's arms are read through once, and its arms without it (in the
    # out reasons too): the triage goal's baseline "x · rescored 5f2c057c" reads "x" there, the same arm.
    full = [
        "false_alarm worse than the baseline b_v1 · rescored 5f2c057c (paired test against the promoted baseline, p 0.03)"
    ]
    page = ["false_alarm worse than the baseline b_v1 (paired test against the promoted baseline, p 0.03)"]
    check(
        "facts_dump: an out reason that names its baseline without the shared re-score is the same",
        FD.same("out", full, page),
    )
    check(
        "facts_dump: an out reason with another p is not the same",
        not FD.same("out", full, [page[0].replace("0.03", "0.04")]),
    )


def thin(facts: dict[str, FactMap]) -> int:
    """How many facts two readers or more give: what the agreement was checked over."""
    n: dict[tuple, int] = {}
    for d in facts.values():
        for fk in d:
            n[fk] = n.get(fk, 0) + 1
    return sum(1 for v in n.values() if v > 1)


def _bite_checks(projects: dict, per_project: dict) -> None:
    """Each stubbed reader must make the agreement fail, naming only its surface."""
    # ── it bites ────────────────────────────────────────────────────────────────────────────────────────────
    print("\nbites (a reader made to work a fact out itself; the check must fail and name it):")
    bites = [
        # (stub, project, the reader's surface, the facts that must differ, the CLI readers to run in its place)
        ("catalog-direction-by-name", "bakeoff", "catalog", {"direction"}, set()),
        (
            "runs-keep-other-references",
            "tutorial",
            "cli",
            {"n_runs", "runs", "latest", "value"},
            {"leaderboard", "run-list"},
        ),
        ("round-limits-primary-only", "fleet", "cli", {"out"}, {"round-evidence"}),
        ("round-guards-live", "fleet", "cli", {"out"}, {"round-evidence"}),
        ("round-guards-live", "fleet", "cli", {"out"}, {"chart-progression"}),
        ("progression-marks-every-arm", "fleet", "cli", {"mark"}, {"chart-progression"}),
        ("lineage-changed-typed", "tutorial", "cli", {"changed"}, {"lineage"}),
        ("added-metrics-unmarked", "tutorial", "catalog", {"added"}, set()),
        ("added-metrics-unmarked", "tutorial", "cli", {"added"}, {"arm-show"}),
        ("conditions-without-served", "scorers", "catalog", {"served"}, set()),
        ("conditions-without-served", "scorers", "cli", {"served"}, {"arm-show"}),
        ("compare-scorer-by-id", "scorers", "cli", {"one_scorer"}, {"comparison-show"}),
    ]
    for stub, name, surface, facts_hit, only in bites:
        p = projects[name]
        facts = dict(per_project[name])
        t = time.time()
        if surface == "catalog":
            got = catalog_reader(p, stub)[0]
        else:
            evh = f"{sys.executable} {PROC} evh --stub {stub} --"
            got = prefixed("cli", cli_reader(p, evh, only=only))[0]
        facts.update(got)
        hit = [
            d
            for d in compare(facts)
            if d["fact"] in facts_hit and not any(e[0] == name and matches(e, d) for e in KNOWN)
        ]
        readers = sorted({r for d in hit for r in d["readers"]})
        print(f"  {stub} on {name} ({time.time() - t:.0f}s): {explain(hit, 3)}")
        check(
            f"bites: {stub}: the check fails on {sorted(facts_hit)}, naming only {surface} readers",
            bool(hit) and all(r.startswith(f"{surface}:") for r in readers),
            readers or "no disagreement: the check did not notice",
        )


def main() -> int:
    t0 = time.time()
    print(f"store: {STORE}")
    names = [EXISTING_NAME] if EXISTING else list(BUILDERS)
    try:
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            projects = dict(zip(names, pool.map(Project, names)))
        print(
            "built: "
            + ", ".join(f"{n} {SPENT[n]['build']:.0f}s" for n in names)
            + f" ({time.time() - t0:.0f}s)"
        )

        def one(name: str) -> tuple[dict[str, FactMap], dict[str, list[str]]]:
            return gather(projects[name])

        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            gathered = dict(zip(names, pool.map(one, names)))
        print(
            "read: "
            + "; ".join(
                f"{n} " + " ".join(f"{k} {v:.0f}s" for k, v in SPENT[n].items() if k != "build")
                for n in names
            )
            + f" ({time.time() - t0:.0f}s)"
        )
        per_project = {n: g[0] for n, g in gathered.items()}
        if os.environ.get(
            "EVH_AGREE_SAVE"
        ):  # every reader's facts, to look at a disagreement without reading again
            Path(os.environ["EVH_AGREE_SAVE"]).write_text(
                json.dumps(
                    {
                        n: {r: [[k, list(key), v] for (k, key), v in d.items()] for r, d in f.items()}
                        for n, f in per_project.items()
                    }
                ),
                encoding="utf-8",
            )
        for name in names:
            facts, why = gathered[name]
            print(f"\n{name}: {len(facts)} readers, {thin(facts)} facts given by two readers or more")
            for r in sorted(why):
                print(f"    {r}: no answer for part: {why[r][0][:150]}")
            check(
                f"{name}: setup: the CLI saw the project's arms",
                any(k == "arms" for d in facts.values() for k, _ in d),
            )
            for kind in ("value", "direction", "runs", "n_runs", "reference", "cost_state", "latest"):
                n = len({r for r, d in facts.items() if any(k == kind for k, _ in d)})
                check(
                    f"{name}: coverage: {kind} is given by 2 readers or more, else the agreement means nothing",
                    n >= 2,
                    n,
                )
            assert_agreement(name, facts)
            arms_shown(name, facts, why)
            superseded_ranked(name, facts)
            if EXISTING:
                arms = sum(
                    len(v)
                    for r, d in facts.items()
                    if r == "cli:arm-list"
                    for (k, _), v in d.items()
                    if k == "arms"
                )
                print(f"    {arms} arms; the inspector was asked about at most {INSPECT_ARMS} per dataset")
                continue
            hand_checks(name, facts)
        if EXISTING:
            print("\nfact x reader (gives / -):")
            print("\n".join(matrix(per_project)))
            print(f"\nwhole test {time.time() - t0:.0f}s")
            return summary()
        dumper_checks(projects["tutorial"])
        runs_list_states_no_value()
        every_kind_written()
        print("\nfact x reader (gives / -), over the five projects:")
        print("\n".join(matrix(per_project)))

        _bite_checks(projects, per_project)
    finally:
        for d in PROJECTS:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\nwhole test {time.time() - t0:.0f}s")
    return summary()


if __name__ == "__main__":
    sys.exit(main())
